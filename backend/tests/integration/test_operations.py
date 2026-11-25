"""Phase 8 operations: operational metrics, monitoring configuration consistency, backup/restore round-trip."""

import json
import re
import shutil
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import psycopg
import pytest
import yaml
from prometheus_client import REGISTRY
from sqlalchemy import update

from app.database.models import AgentExecution, AuditLog, EngineeringTask, TaskApproval
from app.modules.administration import metrics_service as m
from tests.api.test_tasks import create

REPO = Path(__file__).resolve().parents[3]
DASHBOARDS = REPO / "infrastructure" / "grafana" / "provisioning" / "dashboards" / "json"
ALERTS = REPO / "infrastructure" / "prometheus" / "alerts.yml"


def _sample(metric: str, **labels) -> float | None:
    return REGISTRY.get_sample_value(metric, labels)


async def test_refresh_metrics_reports_tasks_approvals_agents_and_queues(authed, app, session_factory):
    task = await create(authed)
    now = datetime.now(UTC)
    async with session_factory() as db:
        await db.execute(update(EngineeringTask).where(EngineeringTask.id == task["id"]).values(
            status="coding", heartbeat_at=now - timedelta(minutes=12)))
        row = await db.get(EngineeringTask, task["id"])
        db.add(TaskApproval(organization_id=row.organization_id, task_id=row.id, approval_type="plan",
                            request_key="plan:1", title="Approve plan", requested_at=now - timedelta(minutes=30)))
        for status, tin, tout, ms in (("completed", 1000, 200, 4000), ("failed", 500, 0, 2000)):
            db.add(AgentExecution(organization_id=row.organization_id, task_id=row.id, agent_name="coding",
                                  status=status, tokens_input=tin, tokens_output=tout, duration_ms=ms,
                                  started_at=now - timedelta(minutes=5), completed_at=now - timedelta(minutes=4)))
        db.add(AgentExecution(organization_id=row.organization_id, task_id=row.id, agent_name="planning",
                              status="completed", tokens_input=9, duration_ms=1,
                              started_at=now - timedelta(hours=3), completed_at=now - timedelta(hours=3)))
        db.add(AuditLog(organization_id=row.organization_id, action="security.secret_detected", outcome="denied"))
        await db.commit()
    redis = app.state.redis
    await redis.rpush("workflows", "job-1", "job-2")

    async with session_factory() as db:
        await m.refresh_metrics(db, redis)

    assert _sample("codepilot_tasks", status="coding") == 1
    assert _sample("codepilot_tasks_stalled") == 1
    assert _sample("codepilot_task_heartbeat_age_seconds") >= 12 * 60
    assert _sample("codepilot_approvals_pending", type="plan") == 1
    assert _sample("codepilot_approval_oldest_pending_seconds") >= 30 * 60
    assert _sample("codepilot_agent_executions_1h", agent="coding", status="completed") == 1
    assert _sample("codepilot_agent_executions_1h", agent="coding", status="failed") == 1
    assert _sample("codepilot_agent_executions_1h", agent="planning", status="completed") is None  # outside window
    assert _sample("codepilot_agent_tokens_1h", agent="coding", direction="input") == 1500
    assert _sample("codepilot_agent_duration_seconds_avg_1h", agent="coding") == 3
    assert _sample("codepilot_queue_length", queue="workflows") == 2
    assert _sample("codepilot_queue_length", queue="sandbox") == 0
    assert _sample("codepilot_active_sessions") >= 1
    assert _sample("codepilot_dependency_up", name="database", required="true") == 1
    assert _sample("codepilot_metrics_refreshed_timestamp_seconds") > 0
    assert _sample("codepilot_secrets_blocked_24h") == 1

    # resolved work disappears from the gauges instead of lingering with stale labels
    async with session_factory() as db:
        await db.execute(update(TaskApproval).values(status="approved"))
        await db.execute(update(EngineeringTask).values(status="completed"))
        await db.commit()
        await m.refresh_metrics(db, redis, include_dependencies=False)
    assert _sample("codepilot_approvals_pending", type="plan") is None
    assert _sample("codepilot_tasks", status="coding") is None
    assert _sample("codepilot_tasks_stalled") == 0

    body = (await authed.get("/metrics")).text
    assert 'codepilot_tasks{status="completed"} 1.0' in body
    assert "codepilot_queue_length" in body


def _exported_metric_names() -> set[str]:
    names = set()
    for metric in REGISTRY.collect():
        names.add(metric.name)
        if metric.type == "counter":  # labelled counters have no samples before the first increment
            names.add(metric.name + "_total")
        for s in metric.samples:
            names.add(s.name)
    return names


_IDENT = re.compile(r"\b(codepilot_[a-z0-9_]+)")


def _metric_refs(expr: str) -> set[str]:
    return set(_IDENT.findall(expr))


def _dashboard_exprs() -> list[tuple[str, str]]:
    out = []
    for path in sorted(DASHBOARDS.glob("*.json")):
        board = json.loads(path.read_text(encoding="utf-8"))
        for panel in board["panels"]:
            for target in panel.get("targets", []):
                out.append((f"{path.name}:{panel['title']}", target["expr"]))
    return out


def _alert_exprs() -> list[tuple[str, str]]:
    rules = yaml.safe_load(ALERTS.read_text(encoding="utf-8"))
    return [(r["alert"], r["expr"]) for g in rules["groups"] for r in g["rules"]]


async def test_dashboards_and_alerts_only_use_exported_metrics(app):
    exported = _exported_metric_names()
    exprs = _dashboard_exprs() + _alert_exprs()
    assert len(_dashboard_exprs()) >= 30 and len(_alert_exprs()) >= 10
    missing = {(where, name) for where, expr in exprs for name in _metric_refs(expr) if name not in exported}
    assert not missing, f"dashboards/alerts reference metrics the application does not export: {sorted(missing)}"


def test_alerts_are_documented_in_the_runbook():
    rules = [r for g in yaml.safe_load(ALERTS.read_text(encoding="utf-8"))["groups"] for r in g["rules"]]
    runbook = (REPO / "docs" / "OPERATIONS.md").read_text(encoding="utf-8")
    for rule in rules:
        assert rule["labels"]["severity"] in {"critical", "warning", "info"}, rule["alert"]
        assert rule["annotations"].get("summary"), rule["alert"]
        assert f"`{rule['alert']}`" in runbook, f"{rule['alert']} has no entry in docs/OPERATIONS.md"


def test_dashboard_files_are_generated_from_source():
    """The committed JSON must match scripts/ops/build_dashboards.py (edit the script, not the JSON)."""
    import importlib.util

    spec = importlib.util.spec_from_file_location("build_dashboards", REPO / "scripts" / "ops" / "build_dashboards.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    for board in (mod.overview(), mod.agents(), mod.security()):
        committed = json.loads((DASHBOARDS / f"{board.uid}.json").read_text(encoding="utf-8"))
        assert committed == json.loads(json.dumps(board.json())), f"{board.uid}.json is stale: run make dashboards"


def _pg_bin(name: str) -> str | None:
    import pgserver

    exe = Path(pgserver.__file__).parent / "pginstall" / "bin" / (name + (".exe" if sys.platform == "win32" else ""))
    return str(exe) if exe.exists() else shutil.which(name)


async def test_backup_restores_into_a_fresh_database(authed, pg_url, tmp_path):
    """The backup script's pg_dump -Fc / pg_restore --no-owner --exit-on-error path on the real schema."""
    pg_dump, pg_restore = _pg_bin("pg_dump"), _pg_bin("pg_restore")
    if not (pg_dump and pg_restore):
        pytest.skip("pg_dump/pg_restore not available")
    task = await create(authed)
    _round_trip(pg_dump, pg_restore, pg_url, tmp_path, task)


def _round_trip(pg_dump: str, pg_restore: str, pg_url: str, tmp_path: Path, task: dict) -> None:
    dump = tmp_path / "postgres.dump"
    subprocess.run([pg_dump, "-d", pg_url, "-Fc", "--no-owner", "--no-privileges", "-f", str(dump)],
                   check=True, capture_output=True)
    toc = subprocess.run([pg_restore, "--list", str(dump)], check=True, capture_output=True, text=True).stdout
    assert "TABLE DATA public engineering_tasks" in toc and "TABLE DATA public audit_logs" in toc

    admin_url = pg_url.rsplit("/", 1)[0] + "/postgres"
    target = pg_url.rsplit("/", 1)[0] + "/codepilot_restore_test"
    with psycopg.connect(admin_url, autocommit=True) as conn:
        conn.execute("DROP DATABASE IF EXISTS codepilot_restore_test WITH (FORCE)")
        conn.execute("CREATE DATABASE codepilot_restore_test")
    try:
        subprocess.run([pg_restore, "-d", target, "--no-owner", "--no-privileges", "--exit-on-error", str(dump)],
                       check=True, capture_output=True)
        with psycopg.connect(pg_url) as src, psycopg.connect(target) as dst:
            for table in ("organizations", "users", "roles", "engineering_tasks", "task_events", "audit_logs",
                          "system_settings", "prompt_versions", "alembic_version"):
                q = f"select count(*) from {table}"  # noqa: S608 - fixed table names
                assert src.execute(q).fetchone() == dst.execute(q).fetchone(), table
            assert dst.execute("select title from engineering_tasks where id = %s",
                               (task["id"],)).fetchone() == (task["title"],)
            assert src.execute("select version_num from alembic_version").fetchone() == \
                dst.execute("select version_num from alembic_version").fetchone()
    finally:
        with psycopg.connect(admin_url, autocommit=True) as conn:
            conn.execute("DROP DATABASE IF EXISTS codepilot_restore_test WITH (FORCE)")


def test_backup_scripts_are_consistent_with_compose():
    compose = yaml.safe_load((REPO / "docker-compose.yml").read_text(encoding="utf-8"))
    services = compose["services"]
    restore = (REPO / "scripts" / "ops" / "restore.sh").read_text(encoding="utf-8")
    stopped = re.search(r"compose stop ([a-z\- ]+?) >", restore).group(1).split()
    app_services = {n for n, s in services.items() if s.get("image", "").startswith("${CODEPILOT_IMAGE_PREFIX")
                    and n not in ("migrate", "package-proxy", "alertmanager-config")}  # no database access
    assert set(stopped) == app_services, "restore.sh must stop every application service before replacing the DB"
    assert "migrate" in services and services["migrate"]["command"] == ["alembic", "upgrade", "head"]
    for name, svc in services.items():
        assert "logging" in svc, f"{name} has no log rotation"
    for worker in ("worker", "sandbox-worker"):
        assert "inspect ping" in " ".join(services[worker]["healthcheck"]["test"])
