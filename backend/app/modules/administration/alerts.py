"""Alert delivery: Alertmanager configuration and the in-app alert receiver.

Prometheus evaluates the rules in ``infrastructure/prometheus/alerts.yml`` and sends firing/resolved alerts to
Alertmanager (``docker compose --profile monitoring``). Alertmanager delivers them to:

- **CodePilot itself** (always): a webhook to ``http://backend:8000/internal/alerts``. Every user who can manage
  settings gets a notification (bell icon) and the alert is written to the audit log. nginx does not proxy
  ``/internal``, and the webhook needs a bearer token derived from ``SESSION_SECRET``.
- **Email, Slack, Microsoft Teams and/or a generic webhook**, when configured in ``.env`` (``ALERT_*``). These
  reach people even when CodePilot itself is down. ``info`` alerts only go to CodePilot.

The configuration is rendered from the environment at start-up by the ``alertmanager-config`` service:

    python -m app.modules.administration.alerts render /config/alertmanager.yml
"""

import hashlib
import hmac
import os
import sys
import uuid
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import yaml
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

WEBHOOK_PATH = "/internal/alerts"
MAX_ALERTS = 100
SEVERITIES = ("critical", "warning", "info")
ALERT_LINK = "/admin/configuration?tab=general"


def webhook_token(session_secret: str) -> str:
    return hmac.new(session_secret.encode(), b"codepilot-alertmanager-webhook", hashlib.sha256).hexdigest()


def _truthy(v: str | None, default: bool) -> bool:
    return default if v in (None, "") else v.strip().lower() in ("1", "true", "yes", "on")


def render_alertmanager_config(env: Mapping[str, str]) -> dict[str, Any]:
    """Alertmanager configuration from ``ALERT_*`` variables (see .env.example)."""
    secret = env.get("SESSION_SECRET", "")
    if not secret:
        raise ValueError("SESSION_SECRET is required (it derives the in-app alert webhook token)")
    backend = env.get("ALERT_CODEPILOT_URL") or f"http://backend:8000{WEBHOOK_PATH}"
    codepilot_hook = {"url": backend, "send_resolved": True, "max_alerts": MAX_ALERTS,
                      "http_config": {"authorization": {"type": "Bearer", "credentials": webhook_token(secret)}}}
    title = '[{{ .Status | toUpper }}{{ if eq .Status "firing" }} x{{ .Alerts.Firing | len }}{{ end }}] ' \
            "{{ .CommonLabels.alertname }} ({{ .CommonLabels.severity }})"
    text = "{{ range .Alerts }}{{ .Annotations.summary }}{{ if .Annotations.description }}: " \
           "{{ .Annotations.description }}{{ end }}\n{{ end }}"

    team: dict[str, Any] = {"name": "team", "webhook_configs": [codepilot_hook]}
    glob: dict[str, Any] = {"resolve_timeout": "5m"}
    channels = []
    if env.get("ALERT_EMAIL_TO"):
        host = env.get("ALERT_SMTP_HOST", "")
        sender = env.get("ALERT_EMAIL_FROM", "")
        if not host or not sender:
            raise ValueError("ALERT_EMAIL_TO needs ALERT_SMTP_HOST (host:port) and ALERT_EMAIL_FROM")
        if ":" not in host:
            raise ValueError("ALERT_SMTP_HOST must be host:port, e.g. smtp.corp.example:587")
        glob.update({"smtp_smarthost": host, "smtp_from": sender,
                     "smtp_require_tls": _truthy(env.get("ALERT_SMTP_REQUIRE_TLS"), True)})
        if env.get("ALERT_SMTP_USERNAME"):
            glob["smtp_auth_username"] = env["ALERT_SMTP_USERNAME"]
            glob["smtp_auth_password"] = env.get("ALERT_SMTP_PASSWORD", "")
        team["email_configs"] = [{"to": to.strip(), "send_resolved": True, "headers": {"Subject": title}}
                                 for to in env["ALERT_EMAIL_TO"].split(",") if to.strip()]
        channels.append("email")
    if env.get("ALERT_SLACK_WEBHOOK_URL"):
        slack = {"api_url": env["ALERT_SLACK_WEBHOOK_URL"], "send_resolved": True, "title": title, "text": text}
        if env.get("ALERT_SLACK_CHANNEL"):
            slack["channel"] = env["ALERT_SLACK_CHANNEL"]
        team["slack_configs"] = [slack]
        channels.append("slack")
    if env.get("ALERT_TEAMS_WEBHOOK_URL"):
        team["msteams_configs"] = [{"webhook_url": env["ALERT_TEAMS_WEBHOOK_URL"], "send_resolved": True,
                                    "title": title, "text": text}]
        channels.append("teams")
    if env.get("ALERT_WEBHOOK_URL"):
        team["webhook_configs"].append({"url": env["ALERT_WEBHOOK_URL"], "send_resolved": True,
                                        "max_alerts": MAX_ALERTS})
        channels.append("webhook")
    if env.get("ALERT_HTTP_PROXY"):
        glob["http_config"] = {"proxy_url": env["ALERT_HTTP_PROXY"]}

    return {
        "global": glob,
        "route": {
            "receiver": "team",
            "group_by": ["alertname", "severity"],
            "group_wait": "30s",
            "group_interval": "5m",
            "repeat_interval": env.get("ALERT_REPEAT_INTERVAL") or "4h",
            "routes": [
                {"matchers": ['severity="info"'], "receiver": "codepilot"},
                {"matchers": ['severity="critical"'], "receiver": "team",
                 "repeat_interval": env.get("ALERT_CRITICAL_REPEAT_INTERVAL") or "1h"},
            ],
        },
        "inhibit_rules": [
            # While the API is down, its stale metrics would only repeat the same news.
            {"source_matchers": ['alertname="CodePilotBackendDown"'],
             "target_matchers": ['alertname="CodePilotMetricsStale"']},
        ],
        "receivers": [team, {"name": "codepilot", "webhook_configs": [codepilot_hook]}],
        # not part of Alertmanager's schema: removed before writing, printed for the operator
        "_channels": channels,
    }


def write_config(path: Path, env: Mapping[str, str]) -> list[str]:
    cfg = render_alertmanager_config(env)
    channels = cfg.pop("_channels")
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text("# Generated from .env by the alertmanager-config service. Do not edit; change ALERT_* "
                   "in .env and recreate the service.\n" + yaml.safe_dump(cfg, sort_keys=False), encoding="utf-8")
    os.chmod(tmp, 0o644)  # read by Alertmanager (another UID); the volume is mounted only by these two services
    os.replace(tmp, path)
    return channels


# ------------------------------------------------------------------ in-app receiver
def _summary(alert: dict) -> tuple[str, str, str]:
    labels = alert.get("labels") or {}
    ann = alert.get("annotations") or {}
    name = str(labels.get("alertname") or "Alert")[:200]
    severity = str(labels.get("severity") or "warning")
    if severity not in SEVERITIES:
        severity = "warning"
    summary = str(ann.get("summary") or name)[:300]
    return name, severity, summary


async def receive_alerts(db: AsyncSession, payload: dict) -> int:
    """Notify every active user who can manage settings, and audit each alert. Returns the number handled."""
    from app.core.permissions import P
    from app.database.models import Organization, Role, User
    from app.modules.audit.service import record_audit
    from app.modules.notifications.service import notify

    alerts = [a for a in (payload.get("alerts") or [])[:MAX_ALERTS] if isinstance(a, dict)]
    if not alerts:
        return 0
    orgs = (await db.execute(select(Organization.id))).scalars().all()
    for org_id in orgs:
        admins = (await db.execute(select(User.id).join(Role, User.role_id == Role.id).where(
            User.organization_id == org_id, User.is_active.is_(True),
            Role.permissions.contains([P.SETTINGS_MANAGE.value])))).scalars().all()
        for alert in alerts:
            name, severity, summary = _summary(alert)
            status = "resolved" if alert.get("status") == "resolved" else "firing"
            description = str((alert.get("annotations") or {}).get("description") or "")[:2000]
            title = f"{'Resolved' if status == 'resolved' else severity.capitalize()}: {summary}"
            await record_audit(db, action=f"ops.alert_{status}", org_id=org_id, resource_type="alert",
                               resource_id=name, outcome="success" if status == "resolved" else "failure",
                               metadata={"alertname": name, "severity": severity, "summary": summary,
                                         "starts_at": alert.get("startsAt"), "ends_at": alert.get("endsAt"),
                                         "labels": {k: str(v)[:200] for k, v in
                                                    list((alert.get("labels") or {}).items())[:20]}})
            for uid in admins:
                await notify(db, org_id, uuid.UUID(str(uid)), f"alert_{status}", title,
                             body=description or None, link=ALERT_LINK)
    return len(alerts)


def main(argv: list[str]) -> int:
    if len(argv) != 3 or argv[1] != "render":
        print("usage: python -m app.modules.administration.alerts render <output file>", file=sys.stderr)
        return 2
    try:
        channels = write_config(Path(argv[2]), os.environ)
    except ValueError as exc:
        print(f"alert configuration error: {exc}", file=sys.stderr)
        return 1
    print(f"Alertmanager configuration written to {argv[2]}; delivery: CodePilot notifications"
          + (", " + ", ".join(channels) if channels else " only (no ALERT_* channel configured)"))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
