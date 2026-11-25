"""Alert delivery: rendered Alertmanager configuration and the in-app receiver (``/internal/alerts``)."""

from pathlib import Path

import pytest
import yaml
from sqlalchemy import select

from app.config import get_settings
from app.database.models import AuditLog, Notification
from app.modules.administration.alerts import SEVERITIES, render_alertmanager_config, webhook_token, write_config
from tests.security.conftest import make_user

REPO = Path(__file__).resolve().parents[3]
SECRET = "s" * 40
FULL = {
    "SESSION_SECRET": SECRET, "ALERT_EMAIL_TO": "ops@corp.example, oncall@corp.example",
    "ALERT_EMAIL_FROM": "codepilot@corp.example", "ALERT_SMTP_HOST": "smtp.corp.example:587",
    "ALERT_SMTP_USERNAME": "codepilot", "ALERT_SMTP_PASSWORD": "pw", "ALERT_SLACK_WEBHOOK_URL": "https://hooks.slack/x",
    "ALERT_SLACK_CHANNEL": "#ops", "ALERT_TEAMS_WEBHOOK_URL": "https://teams/x", "ALERT_WEBHOOK_URL": "https://pd/x",
    "ALERT_HTTP_PROXY": "http://proxy.corp:8080",
}


def _receiver(cfg, name):
    return next(r for r in cfg["receivers"] if r["name"] == name)


def test_minimal_configuration_delivers_in_app_only():
    cfg = render_alertmanager_config({"SESSION_SECRET": SECRET})
    assert cfg.pop("_channels") == []
    team = _receiver(cfg, "team")
    assert list(team) == ["name", "webhook_configs"]
    hook = team["webhook_configs"][0]
    assert hook["url"] == "http://backend:8000/internal/alerts" and hook["send_resolved"] is True
    assert hook["http_config"]["authorization"]["credentials"] == webhook_token(SECRET)


def test_full_configuration_routes_every_channel():
    cfg = render_alertmanager_config(FULL)
    assert cfg.pop("_channels") == ["email", "slack", "teams", "webhook"]
    team = _receiver(cfg, "team")
    assert [e["to"] for e in team["email_configs"]] == ["ops@corp.example", "oncall@corp.example"]
    assert cfg["global"]["smtp_smarthost"] == "smtp.corp.example:587" and cfg["global"]["smtp_require_tls"] is True
    assert team["slack_configs"][0]["channel"] == "#ops" and team["msteams_configs"][0]["webhook_url"]
    assert [w["url"] for w in team["webhook_configs"]][1] == "https://pd/x"
    assert cfg["global"]["http_config"]["proxy_url"] == "http://proxy.corp:8080"
    routes = {r["matchers"][0]: r for r in cfg["route"]["routes"]}
    assert routes['severity="info"']["receiver"] == "codepilot"  # info never pages people
    assert routes['severity="critical"']["repeat_interval"] == "1h"


@pytest.mark.parametrize("env, message", [
    ({}, "SESSION_SECRET"),
    ({"SESSION_SECRET": SECRET, "ALERT_EMAIL_TO": "a@b"}, "ALERT_SMTP_HOST"),
    ({"SESSION_SECRET": SECRET, "ALERT_EMAIL_TO": "a@b", "ALERT_EMAIL_FROM": "c@d", "ALERT_SMTP_HOST": "smtp"},
     "host:port"),
])
def test_configuration_errors_are_explained(env, message):
    with pytest.raises(ValueError, match=message):
        render_alertmanager_config(env)


def test_written_file_is_valid_alertmanager_yaml(tmp_path):
    out = tmp_path / "am" / "alertmanager.yml"
    assert write_config(out, FULL) == ["email", "slack", "teams", "webhook"]
    cfg = yaml.safe_load(out.read_text())
    assert "_channels" not in cfg and set(cfg) == {"global", "route", "inhibit_rules", "receivers"}
    names = {r["name"] for r in cfg["receivers"]}
    assert cfg["route"]["receiver"] in names and all(r["receiver"] in names for r in cfg["route"]["routes"])


def test_every_alert_rule_has_a_routed_severity():
    rules = yaml.safe_load((REPO / "infrastructure/prometheus/alerts.yml").read_text(encoding="utf-8"))
    for group in rules["groups"]:
        for rule in group["rules"]:
            assert rule["labels"]["severity"] in SEVERITIES, rule["alert"]


def test_compose_and_prometheus_wire_alertmanager():
    compose = yaml.safe_load((REPO / "docker-compose.yml").read_text(encoding="utf-8"))["services"]
    am, cfg = compose["alertmanager"], compose["alertmanager-config"]
    assert am["profiles"] == ["monitoring"] and cfg["profiles"] == ["monitoring"]
    assert am["depends_on"]["alertmanager-config"]["condition"] == "service_completed_successfully"
    assert cfg["network_mode"] == "none"
    assert cfg["command"][-2:] == ["render", "/config/alertmanager.yml"]
    prom = yaml.safe_load((REPO / "infrastructure/prometheus/prometheus.yml").read_text(encoding="utf-8"))
    assert prom["alerting"]["alertmanagers"][0]["static_configs"][0]["targets"] == ["alertmanager:9093"]
    nginx = (REPO / "infrastructure/nginx/nginx.conf").read_text(encoding="utf-8")
    assert "/internal" not in nginx  # the webhook is reachable inside the compose network only


PAYLOAD = {"version": "4", "status": "firing", "receiver": "team", "alerts": [
    {"status": "firing", "labels": {"alertname": "CodePilotStalledTasks", "severity": "warning"},
     "annotations": {"summary": "2 tasks without heartbeat", "description": "See OPERATIONS.md"},
     "startsAt": "2026-11-25T10:00:00Z"},
    {"status": "resolved", "labels": {"alertname": "CodePilotQueueBacklog", "severity": "critical"},
     "annotations": {"summary": "Queue backlog"}, "startsAt": "2026-11-25T09:00:00Z"},
]}


async def test_webhook_requires_the_derived_token(client):
    assert (await client.post("/internal/alerts", json=PAYLOAD)).status_code == 401
    bad = await client.post("/internal/alerts", json=PAYLOAD, headers={"Authorization": "Bearer nope"})
    assert bad.status_code == 401


async def test_webhook_notifies_administrators_and_audits(client, session_factory):
    admin = await make_user(session_factory, "ada", "admin")
    dev = await make_user(session_factory, "dev", "developer")
    token = webhook_token(get_settings().session_secret)
    resp = await client.post("/internal/alerts", json=PAYLOAD, headers={"Authorization": f"Bearer {token}"})
    assert resp.status_code == 200 and resp.json() == {"received": 2}
    async with session_factory() as db:
        notes = (await db.execute(select(Notification))).scalars().all()
        audits = (await db.execute(select(AuditLog).where(AuditLog.action.like("ops.alert_%")))).scalars().all()
    assert {n.user_id for n in notes} >= {admin.id} and dev.id not in {n.user_id for n in notes}
    titles = sorted(n.title for n in notes if n.user_id == admin.id)
    assert titles == ["Resolved: Queue backlog", "Warning: 2 tasks without heartbeat"]
    assert {a.action for a in audits} == {"ops.alert_firing", "ops.alert_resolved"}
    bad = await client.post("/internal/alerts", content=b"[]", headers={"Authorization": f"Bearer {token}",
                                                                       "Content-Type": "application/json"})
    assert bad.status_code == 400
