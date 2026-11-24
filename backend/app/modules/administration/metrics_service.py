"""Operational metrics for Prometheus (spec Phase 8 "operational monitoring").

Workers (Celery) are separate processes without an HTTP endpoint, so their activity is measured from the shared
state instead: the API process refreshes these gauges from Postgres and Redis every ``METRICS_REFRESH_SECONDS``
and serves them on /metrics together with the request histogram and security counters. All gauges are
organization-wide totals; nothing user-identifying is exported.
"""

import asyncio
import logging
import time
from datetime import UTC, datetime, timedelta

from prometheus_client import Gauge
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import (
    AgentExecution,
    AuditLog,
    EngineeringTask,
    RepositoryIndex,
    TaskApproval,
    TestRun,
    UserSession,
)
from app.modules.engineering_tasks.lifecycle import RUNNING

log = logging.getLogger(__name__)

WINDOW = timedelta(hours=1)
QUEUES = ("workflows", "sandbox", "indexing", "maintenance")
STALL_AFTER = timedelta(minutes=5)

TASKS = Gauge("codepilot_tasks", "Engineering tasks by status", ["status"])
TASKS_STALLED = Gauge("codepilot_tasks_stalled", "Running tasks without a worker heartbeat for 5 minutes")
HEARTBEAT_AGE = Gauge("codepilot_task_heartbeat_age_seconds", "Oldest worker heartbeat among running tasks")
APPROVALS = Gauge("codepilot_approvals_pending", "Pending human approvals", ["type"])
APPROVAL_AGE = Gauge("codepilot_approval_oldest_pending_seconds", "Age of the oldest pending approval")
QUEUE = Gauge("codepilot_queue_length", "Jobs waiting in a Celery queue", ["queue"])
DEPENDENCY = Gauge("codepilot_dependency_up", "Dependency health (1 = ok)", ["name", "required"])
AGENT_RUNS = Gauge("codepilot_agent_executions_1h", "Agent executions finished in the last hour", ["agent", "status"])
AGENT_TOKENS = Gauge("codepilot_agent_tokens_1h", "LLM tokens used by agents in the last hour", ["agent", "direction"])
AGENT_DURATION = Gauge("codepilot_agent_duration_seconds_avg_1h", "Average agent execution time, last hour", ["agent"])
SANDBOX_RUNS = Gauge("codepilot_sandbox_runs_1h", "Sandbox test runs in the last hour", ["status"])
SANDBOX_DURATION = Gauge("codepilot_sandbox_duration_seconds_avg_1h", "Average sandbox run time, last hour")
INDEX_RUNS = Gauge("codepilot_index_runs_24h", "Repository index runs in the last 24 hours", ["status"])
SESSIONS = Gauge("codepilot_active_sessions", "Signed-in sessions")
# Secret scanning runs in the workflow worker, which Prometheus does not scrape: count it from the audit log.
SECRETS_BLOCKED = Gauge("codepilot_secrets_blocked_24h", "Commits blocked by secret scanning, last 24 hours")
REFRESHED = Gauge("codepilot_metrics_refreshed_timestamp_seconds", "When the operational gauges were last refreshed")
REFRESH_ERRORS = Gauge("codepilot_metrics_refresh_failed", "1 if the last refresh failed")


def _set(gauge: Gauge, rows, *, value_index: int = -1) -> None:
    gauge.clear()
    for row in rows:
        gauge.labels(*[str(x) for x in row[:value_index]]).set(float(row[value_index] or 0))


async def refresh_metrics(db: AsyncSession, redis=None, *, include_dependencies: bool = True) -> None:
    now = datetime.now(UTC)
    since = now - WINDOW
    running = [s.value for s in RUNNING]

    _set(TASKS, (await db.execute(select(EngineeringTask.status, func.count()).group_by(EngineeringTask.status))).all())
    TASKS_STALLED.set((await db.execute(select(func.count()).select_from(EngineeringTask).where(
        EngineeringTask.status.in_(running), EngineeringTask.heartbeat_at < now - STALL_AFTER))).scalar_one())
    oldest_beat = (await db.execute(select(func.min(EngineeringTask.heartbeat_at)).where(
        EngineeringTask.status.in_(running)))).scalar()
    HEARTBEAT_AGE.set((now - oldest_beat).total_seconds() if oldest_beat else 0)

    pending = TaskApproval.status == "pending"
    _set(APPROVALS, (await db.execute(select(TaskApproval.approval_type, func.count()).where(pending)
                                      .group_by(TaskApproval.approval_type))).all())
    oldest = (await db.execute(select(func.min(TaskApproval.requested_at)).where(pending))).scalar()
    APPROVAL_AGE.set((now - oldest).total_seconds() if oldest else 0)

    finished = AgentExecution.completed_at >= since
    by_agent = (AgentExecution.agent_name, AgentExecution.status)
    _set(AGENT_RUNS, (await db.execute(select(*by_agent, func.count()).where(finished).group_by(*by_agent))).all())
    tokens = (await db.execute(select(AgentExecution.agent_name, func.sum(AgentExecution.tokens_input),
                                      func.sum(AgentExecution.tokens_output), func.avg(AgentExecution.duration_ms))
                               .where(finished).group_by(AgentExecution.agent_name))).all()
    AGENT_TOKENS.clear()
    AGENT_DURATION.clear()
    for agent, tin, tout, avg_ms in tokens:
        AGENT_TOKENS.labels(agent, "input").set(float(tin or 0))
        AGENT_TOKENS.labels(agent, "output").set(float(tout or 0))
        AGENT_DURATION.labels(agent).set(float(avg_ms or 0) / 1000)

    _set(SANDBOX_RUNS, (await db.execute(select(TestRun.status, func.count()).where(TestRun.created_at >= since)
                                         .group_by(TestRun.status))).all())
    avg_sandbox = (await db.execute(select(func.avg(TestRun.duration_ms)).where(TestRun.created_at >= since))).scalar()
    SANDBOX_DURATION.set(float(avg_sandbox or 0) / 1000)
    _set(INDEX_RUNS, (await db.execute(select(RepositoryIndex.status, func.count()).where(
        RepositoryIndex.created_at >= now - timedelta(hours=24)).group_by(RepositoryIndex.status))).all())
    SESSIONS.set((await db.execute(select(func.count()).select_from(UserSession).where(
        UserSession.revoked_at.is_(None), UserSession.expires_at > now))).scalar_one())
    SECRETS_BLOCKED.set((await db.execute(select(func.count()).select_from(AuditLog).where(
        AuditLog.action == "security.secret_detected", AuditLog.created_at >= now - timedelta(hours=24)))).scalar_one())

    if redis is not None:
        QUEUE.clear()
        for q in QUEUES:
            try:
                QUEUE.labels(q).set(float(await redis.llen(q)))
            except Exception:  # queue key of another type / redis down: reported via dependency_up
                QUEUE.labels(q).set(0)
    if include_dependencies:
        from app.modules.administration.health_service import check_health

        report = await check_health(redis, include_optional=True)
        DEPENDENCY.clear()
        for kind, items in (("true", report.get("required", [])), ("false", report.get("optional", []))):
            for item in items:
                DEPENDENCY.labels(item["name"], kind).set(1 if item["status"] in ("ok", "configured") else 0)
    REFRESHED.set(time.time())


async def metrics_loop(app, interval: float) -> None:
    """Background refresh in the API process; failures are logged and exported, never raised."""
    from app.database.session import get_session_factory

    while True:
        try:
            async with get_session_factory()() as db:
                await refresh_metrics(db, getattr(app.state, "redis", None))
            REFRESH_ERRORS.set(0)
        except asyncio.CancelledError:
            raise
        except Exception:
            REFRESH_ERRORS.set(1)
            log.warning("Metrics refresh failed", exc_info=True)
        await asyncio.sleep(interval)
