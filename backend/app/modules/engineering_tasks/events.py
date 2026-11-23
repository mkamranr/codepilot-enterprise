"""Persistent task events + status/stage updates. ``task_events`` is the source of truth; Redis only wakes
SSE subscribers after the transaction commits."""

import asyncio
import logging
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import event as sa_event
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from app.core.events import EventBus
from app.core.redaction import redact_text, redact_value
from app.database.models import EngineeringTask, TaskEvent
from app.modules.audit.service import record_audit
from app.modules.engineering_tasks.lifecycle import TaskStatus, progress_for, validate_transition

log = logging.getLogger(__name__)
_PENDING_KEY = "codepilot_pending_notifications"
DISPATCH_KEY = "codepilot_dispatch"
_bus: EventBus | None = None


def set_event_bus(bus: EventBus | None) -> None:
    global _bus
    _bus = bus


@sa_event.listens_for(Session, "after_commit")
def _after_commit(session: Session) -> None:
    for dispatch in session.info.pop(DISPATCH_KEY, []):
        try:
            dispatch()
        except Exception:
            log.exception("Failed to dispatch workflow job; the recovery job will pick the task up")
    pending = session.info.pop(_PENDING_KEY, [])
    if not pending or _bus is None:
        return
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return
    for org_id, task_id, seq, etype in pending:
        loop.create_task(_bus.notify_task(org_id, task_id, seq, etype))


@sa_event.listens_for(Session, "after_rollback")
def _after_rollback(session: Session) -> None:
    session.info.pop(_PENDING_KEY, None)
    session.info.pop(DISPATCH_KEY, None)


def dispatch_after_commit(db: AsyncSession, fn) -> None:
    """Run ``fn`` only once the current transaction commits (the worker must see committed rows)."""
    db.sync_session.info.setdefault(DISPATCH_KEY, []).append(fn)


class TaskEventService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def emit(self, task: EngineeringTask, event_type: str, message: str, *, level: str = "info",
                   agent: str | None = None, stage: str | None = None, data: dict[str, Any] | None = None,
                   actor_user_id: uuid.UUID | None = None) -> TaskEvent:
        seq = (await self.db.execute(
            update(EngineeringTask).where(EngineeringTask.id == task.id)
            .values(event_seq=EngineeringTask.event_seq + 1).returning(EngineeringTask.event_seq)
        )).scalar_one()
        task.event_seq = seq
        ev = TaskEvent(organization_id=task.organization_id, task_id=task.id, sequence=seq, event_type=event_type,
                       level=level, agent=agent, stage=stage, message=redact_text(message)[:4000],
                       data=redact_value(data or {}), actor_user_id=actor_user_id, created_at=datetime.now(UTC))
        self.db.add(ev)
        await self.db.flush()
        self.db.sync_session.info.setdefault(_PENDING_KEY, []).append(
            (task.organization_id, task.id, seq, event_type))
        return ev

    async def set_status(self, task: EngineeringTask, status: TaskStatus | str, *, message: str | None = None,
                         actor_user_id: uuid.UUID | None = None, data: dict | None = None) -> None:
        new = TaskStatus(status)
        if task.status == new.value:
            return
        validate_transition(task.status, new.value)
        old = task.status
        task.status = new.value
        now = datetime.now(UTC)
        if new == TaskStatus.QUEUED:
            task.queued_at = now
        if new in (TaskStatus.COMPLETED, TaskStatus.FAILED, TaskStatus.CANCELLED):
            task.execution_completed_at = now
        if new == TaskStatus.COMPLETED:
            task.progress = 100
        await self.emit(task, "task.status_changed", message or f"Status changed to {new.value.replace('_', ' ')}",
                        data={"from": old, "to": new.value, **(data or {})}, actor_user_id=actor_user_id)
        await record_audit(self.db, action="task.status_changed", org_id=task.organization_id,
                           user_id=actor_user_id, resource_type="engineering_task", resource_id=task.id,
                           metadata={"from": old, "to": new.value})

    async def set_stage(self, task: EngineeringTask, stage: str, status: str, *, iteration: int | None = None,
                        detail: str | None = None, agent: str | None = None) -> None:
        """status: pending | running | awaiting | completed | failed | skipped"""
        states = dict(task.stage_states or {})
        entry = dict(states.get(stage) or {})
        now = datetime.now(UTC).isoformat()
        if status == "running" and entry.get("status") != "running":
            entry["started_at"] = now
            entry.pop("completed_at", None)
        if status in ("completed", "failed", "skipped"):
            entry["completed_at"] = now
            entry.setdefault("started_at", now)
        entry["status"] = status
        if iteration is not None:
            entry["iteration"] = iteration
        if detail is not None:
            entry["detail"] = detail
        states[stage] = entry
        task.stage_states = states
        task.current_stage = stage
        if agent is not None or status == "running":
            task.current_agent = agent
        task.progress = max(task.progress or 0, progress_for(stage, status))
        await self.emit(task, "task.progress_updated", f"{stage.replace('_', ' ').title()}: {status}",
                        stage=stage, agent=agent, data={"stage": stage, "status": status, "iteration": iteration,
                                                        "progress": task.progress, "detail": detail})
