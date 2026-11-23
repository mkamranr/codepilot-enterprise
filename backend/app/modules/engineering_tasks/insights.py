"""Read-only aggregates for the dashboard, agents, projects and reports screens.

Everything is computed from tasks the current user may see (``TaskService.visible_tasks_query``), so numbers never
leak information about projects the user cannot access in GitLab.
"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Any

from sqlalchemy import Select, and_, case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import AgentConfiguration, AgentExecution, EngineeringTask, MergeRequest, PromptVersion
from app.dependencies import CurrentUser
from app.modules.engineering_tasks.lifecycle import RUNNING, WAITING, TaskStatus
from app.modules.engineering_tasks.service import TaskService

ACTIVE_STATUSES = [s.value for s in RUNNING] + [TaskStatus.QUEUED.value]
WAITING_STATUSES = [s.value for s in WAITING]
PERIODS = {"7d": 7, "30d": 30, "90d": 90}


def _visible_ids(db: AsyncSession, current: CurrentUser) -> Select:
    return TaskService(db).visible_tasks_query(current).with_only_columns(EngineeringTask.id)


def _pct_change(now: float, before: float) -> float | None:
    if not before:
        return None
    return round((now - before) / before * 100, 1)


# ---------------------------------------------------------------------------------------------- projects
async def project_task_stats(db: AsyncSession, current: CurrentUser,
                             project_ids: list[uuid.UUID]) -> dict[uuid.UUID, dict[str, Any]]:
    if not project_ids:
        return {}
    t = EngineeringTask
    rows = (await db.execute(
        select(t.project_id,
               func.count(),
               func.count().filter(t.status.in_(ACTIVE_STATUSES)),
               func.count().filter(t.status.in_(WAITING_STATUSES)),
               func.count().filter(t.status == TaskStatus.COMPLETED.value),
               func.count().filter(t.status == TaskStatus.FAILED.value),
               func.max(t.updated_at))
        .where(t.id.in_(_visible_ids(db, current)), t.project_id.in_(project_ids))
        .group_by(t.project_id))).all()
    out = {}
    for pid, total, active, waiting, completed, failed, last in rows:
        finished = completed + failed
        out[pid] = {
            "total": total, "active": active, "awaiting_approval": waiting, "completed": completed, "failed": failed,
            "success_rate": round(completed / finished * 100) if finished else None,
            "last_task_at": last.isoformat() if last else None,
        }
    return out


def project_status(stats: dict | None) -> str:
    """UI status of a project from CodePilot's point of view."""
    if not stats or not stats["total"]:
        return "not_started"
    if stats["awaiting_approval"]:
        return "needs_approval"
    if stats["active"]:
        return "active"
    return "idle"


# --------------------------------------------------------------------------------------------- dashboard
async def dashboard_insights(db: AsyncSession, current: CurrentUser, period: str) -> dict[str, Any]:
    days = PERIODS.get(period, 7)
    now = datetime.now(UTC)
    start = now - timedelta(days=days)
    prev_start = start - timedelta(days=days)
    t = EngineeringTask
    visible = _visible_ids(db, current)

    async def window(a: datetime, b: datetime) -> dict[str, float]:
        created, completed, avg_secs = (await db.execute(
            select(func.count().filter(and_(t.created_at >= a, t.created_at < b)),
                   func.count().filter(and_(t.status == TaskStatus.COMPLETED.value,
                                            t.execution_completed_at >= a, t.execution_completed_at < b)),
                   func.avg(case((and_(t.status == TaskStatus.COMPLETED.value, t.execution_completed_at >= a,
                                       t.execution_completed_at < b),
                                  func.extract("epoch", t.execution_completed_at - t.execution_started_at)))))
            .where(t.id.in_(visible)))).one()
        mrs = (await db.execute(select(func.count()).select_from(MergeRequest).where(
            MergeRequest.task_id.in_(visible), MergeRequest.created_at >= a, MergeRequest.created_at < b))).scalar_one()
        return {"created": created, "completed": completed, "avg_completion_seconds": float(avg_secs or 0),
                "merge_requests": mrs}

    cur, prev = await window(start, now), await window(prev_start, start)

    # completed tasks per day, current vs previous period (aligned by day offset)
    day = func.date_trunc("day", t.execution_completed_at)
    per_day = dict((await db.execute(
        select(day, func.count()).where(t.id.in_(visible), t.status == TaskStatus.COMPLETED.value,
                                        t.execution_completed_at >= prev_start)
        .group_by(day))).all())
    per_day = {k.date(): v for k, v in per_day.items()}
    series = []
    for i in range(days):
        d: date = (start + timedelta(days=i + 1)).date()
        series.append({"date": d.isoformat(), "completed": per_day.get(d, 0),
                       "previous": per_day.get(d - timedelta(days=days), 0)})

    return {
        "period": period if period in PERIODS else "7d",
        "period_metrics": {
            "tasks_created": cur["created"], "tasks_completed": cur["completed"],
            "avg_completion_seconds": round(cur["avg_completion_seconds"]) or None,
            "merge_requests": cur["merge_requests"],
            "trends": {
                "tasks_created": _pct_change(cur["created"], prev["created"]),
                "tasks_completed": _pct_change(cur["completed"], prev["completed"]),
                # lower is better; the UI colours it accordingly
                "avg_completion_seconds": _pct_change(cur["avg_completion_seconds"], prev["avg_completion_seconds"]),
                "merge_requests": _pct_change(cur["merge_requests"], prev["merge_requests"]),
            },
        },
        "series": series,
        "agent_status": await agent_status_counts(db, current),
    }


# ------------------------------------------------------------------------------------------------ agents
async def _agents(db: AsyncSession, current: CurrentUser) -> list[AgentConfiguration]:
    return list((await db.execute(select(AgentConfiguration).where(
        AgentConfiguration.organization_id == current.org_id).order_by(AgentConfiguration.name))).scalars())


async def _running(db: AsyncSession, current: CurrentUser) -> dict[str, list[tuple[AgentExecution, EngineeringTask]]]:
    rows = (await db.execute(
        select(AgentExecution, EngineeringTask).join(EngineeringTask, EngineeringTask.id == AgentExecution.task_id)
        .where(AgentExecution.status == "running", AgentExecution.task_id.in_(_visible_ids(db, current)),
               EngineeringTask.status.in_(ACTIVE_STATUSES))
        .order_by(AgentExecution.started_at.desc()))).all()
    out: dict[str, list] = {}
    for ex, task in rows:
        out.setdefault(ex.agent_name, []).append((ex, task))
    return out


def _status(agent: AgentConfiguration, running: dict) -> str:
    if not agent.enabled:
        return "offline"
    return "busy" if running.get(agent.name) else "healthy"


async def agent_status_counts(db: AsyncSession, current: CurrentUser) -> dict[str, int]:
    agents, running = await _agents(db, current), await _running(db, current)
    counts = {"healthy": 0, "busy": 0, "offline": 0}
    for a in agents:
        counts[_status(a, running)] += 1
    return counts


def _current_task(ex: AgentExecution, task: EngineeringTask) -> dict[str, Any]:
    return {"task_id": str(task.id), "title": task.title, "project": task.project.path_with_namespace,
            "stage": ex.stage, "iteration": ex.iteration, "progress": task.progress, "status": task.status,
            "started_at": ex.started_at.isoformat()}


async def _stats(db: AsyncSession, current: CurrentUser, days: int) -> dict[str, dict[str, Any]]:
    e = AgentExecution
    since = datetime.now(UTC) - timedelta(days=days)
    rows = (await db.execute(
        select(e.agent_name, func.count(),
               func.count().filter(e.status == "completed"), func.count().filter(e.status == "failed"),
               func.count(func.distinct(e.task_id)).filter(e.status == "completed"),
               func.avg(e.duration_ms).filter(e.status == "completed"),
               func.coalesce(func.sum(e.tokens_input + e.tokens_output), 0), func.max(e.started_at))
        .where(e.task_id.in_(_visible_ids(db, current)), e.started_at >= since)
        .group_by(e.agent_name))).all()
    day = func.date_trunc("day", e.started_at)
    daily_rows = (await db.execute(
        select(e.agent_name, day, func.count()).where(e.task_id.in_(_visible_ids(db, current)), e.started_at >= since,
                                                       e.status == "completed")
        .group_by(e.agent_name, day))).all()
    daily: dict[str, dict[date, int]] = {}
    for name, d, c in daily_rows:
        daily.setdefault(name, {})[d.date()] = c
    today = datetime.now(UTC).date()
    out = {}
    for name, runs, ok, failed, tasks_done, avg_ms, tokens, last in rows:
        finished = ok + failed
        out[name] = {
            "executions": runs, "completed": ok, "failed": failed, "tasks_completed": tasks_done,
            "success_rate": round(ok / finished * 100, 1) if finished else None,
            "avg_duration_ms": round(avg_ms) if avg_ms else None, "tokens": int(tokens),
            "last_active_at": last.isoformat() if last else None,
            "daily": [daily.get(name, {}).get(today - timedelta(days=i), 0) for i in range(min(days, 14) - 1, -1, -1)],
        }
    return out


def _agent_row(a: AgentConfiguration, running: dict, stats: dict) -> dict[str, Any]:
    current = running.get(a.name, [])
    return {
        "id": str(a.id), "name": a.name, "display_name": a.display_name, "description": a.description,
        "enabled": a.enabled,
        "status": _status(a, running),
        "model": a.model_profile.model_identifier if a.model_profile else None,
        "model_profile": a.model_profile.name if a.model_profile else None,
        "uses_llm": (a.configuration or {}).get("uses_llm", True),
        "current_tasks": [_current_task(ex, t) for ex, t in current],
        "stats": stats.get(a.name) or {"executions": 0, "completed": 0, "failed": 0, "tasks_completed": 0,
                                       "success_rate": None, "avg_duration_ms": None, "tokens": 0,
                                       "last_active_at": None, "daily": [0] * 14},
    }


async def agents_overview(db: AsyncSession, current: CurrentUser, days: int = 30) -> list[dict[str, Any]]:
    agents, running, stats = await _agents(db, current), await _running(db, current), await _stats(db, current, days)
    return [_agent_row(a, running, stats) for a in agents]


async def agent_detail(db: AsyncSession, current: CurrentUser, name: str, days: int = 30) -> dict[str, Any] | None:
    agent = next((a for a in await _agents(db, current) if a.name == name), None)
    if agent is None:
        return None
    running, stats = await _running(db, current), await _stats(db, current, days)
    recent = (await db.execute(
        select(AgentExecution, EngineeringTask).join(EngineeringTask, EngineeringTask.id == AgentExecution.task_id)
        .where(AgentExecution.agent_name == name, AgentExecution.task_id.in_(_visible_ids(db, current)))
        .order_by(AgentExecution.started_at.desc()).limit(25))).all()
    prompt = (await db.execute(select(PromptVersion.version).where(
        PromptVersion.agent_id == agent.id, PromptVersion.is_active.is_(True)))).scalar_one_or_none()
    return {
        **_agent_row(agent, running, stats),
        "configuration": {"max_iterations": agent.max_iterations, "max_tokens": agent.max_tokens,
                          "timeout_seconds": agent.timeout_seconds, "retry_limit": agent.retry_limit,
                          "allowed_tools": agent.allowed_tools or [], "required_approval": agent.required_approval,
                          "active_prompt_version": prompt,
                          "model_profile_id": str(agent.model_profile_id) if agent.model_profile_id else None,
                          "settings": agent.configuration or {}},
        "recent_executions": [{
            "id": str(ex.id), "task_id": str(task.id), "task_title": task.title,
            "project": task.project.path_with_namespace, "stage": ex.stage, "iteration": ex.iteration,
            "status": ex.status, "model": ex.model_identifier, "tokens": ex.tokens_input + ex.tokens_output,
            "duration_ms": ex.duration_ms, "error": ex.error, "started_at": ex.started_at.isoformat(),
        } for ex, task in recent],
    }
