"""Runs (or resumes) one engineering task's LangGraph from its PostgreSQL checkpoint.

Invoked by the Celery ``workflows`` worker for start, approval resume, retry and stalled-task recovery.
A per-task PostgreSQL advisory lock guarantees a single executor per task even with duplicate deliveries.
"""

import logging
import uuid
from datetime import UTC, datetime
from typing import Any

from langgraph.types import Command
from sqlalchemy import text

from app.core.logging import task_id_var
from app.database.models import EngineeringTask
from app.modules.engineering_tasks.events import TaskEventService
from app.modules.engineering_tasks.lifecycle import TERMINAL, TaskStatus
from app.modules.engineering_tasks.service import TaskService
from app.workflows.checkpointing import config_for, open_checkpointer
from app.workflows.deps import WorkflowDeps
from app.workflows.graph_builder import build_graph
from app.workflows.nodes import WorkflowCancelled, WorkflowNodes, describe_error

log = logging.getLogger(__name__)


def initial_state(task: EngineeringTask) -> dict:
    return {"task_id": str(task.id), "user_id": str(task.user_id), "org_id": str(task.organization_id),
            "project_id": str(task.project_id)}


async def _force_status(ev: TaskEventService, task: EngineeringTask, status: TaskStatus, message: str) -> None:
    try:
        await ev.set_status(task, status, message=message)
    except Exception:  # an unusual transition (e.g. failure mid-MR) must still be recorded
        old, task.status = task.status, status.value
        task.execution_completed_at = datetime.now(UTC)
        await ev.emit(task, "task.status_changed", message, data={"from": old, "to": status.value})


async def run_workflow(task_id: str, resume: dict[str, Any] | None, deps: WorkflowDeps) -> str:
    """Returns one of: completed | stopped | interrupted | cancelled | failed | locked | skipped."""
    token = task_id_var.set(task_id)
    lock_key = f"codepilot-task:{task_id}"
    # The lock lives on a dedicated AUTOCOMMIT connection: an idle open transaction would block the
    # checkpointer's ``CREATE INDEX CONCURRENTLY`` migrations. If the worker dies, the connection (and lock) go.
    engine = deps.session_factory.kw["bind"]
    try:
        async with engine.connect() as raw:
            conn = await raw.execution_options(isolation_level="AUTOCOMMIT")
            got = (await conn.execute(text("SELECT pg_try_advisory_lock(hashtext(:k))"), {"k": lock_key})).scalar()
            if not got:
                log.info("Task %s is already being executed by another worker", task_id)
                return "locked"
            try:
                return await _run_locked(task_id, resume, deps)
            finally:
                await conn.execute(text("SELECT pg_advisory_unlock(hashtext(:k))"), {"k": lock_key})
    finally:
        task_id_var.reset(token)


async def _run_locked(task_id: str, resume: dict[str, Any] | None, deps: WorkflowDeps) -> str:
    sf = deps.session_factory
    async with sf() as db:
        task = await db.get(EngineeringTask, uuid.UUID(task_id))
        if task is None or task.status in {s.value for s in TERMINAL} | {TaskStatus.DRAFT.value}:
            return "skipped"
        init = initial_state(task)

    config = config_for(task_id)
    async with open_checkpointer(deps.psycopg_url) as saver:
        graph = build_graph(WorkflowNodes(deps), saver)
        snap = await graph.aget_state(config)
        has_checkpoint = bool(snap.values) or bool(snap.next)
        pending_interrupt = any(t.interrupts for t in snap.tasks) if snap.tasks else False
        if not has_checkpoint:
            inp: Any = init
        elif resume is not None and pending_interrupt:
            inp = Command(resume=resume)
        elif snap.next:
            inp = None  # resume after crash / retry: re-run the node that did not complete
        else:
            return "skipped"  # graph already finished

        try:
            await graph.ainvoke(inp, config)
        except WorkflowCancelled:
            async with sf() as db:
                task = await db.get(EngineeringTask, uuid.UUID(task_id))
                await TaskService(db, None).expire_pending_approvals(task, "Task cancelled")
                ev = TaskEventService(db)
                task.current_agent = None
                await _force_status(ev, task, TaskStatus.CANCELLED, "Task cancelled; checkpoint preserved")
                await db.commit()
            return "cancelled"
        except Exception as exc:
            err = describe_error(exc)
            log.warning("Workflow for task %s failed: %s", task_id, err["code"],
                        exc_info=not err["code"] or err["code"] == "internal_error")
            async with sf() as db:
                task = await db.get(EngineeringTask, uuid.UUID(task_id))
                ev = TaskEventService(db)
                task.error = {**err, "stage": task.current_stage, "at": datetime.now(UTC).isoformat()}
                if task.current_stage:
                    await ev.set_stage(task, task.current_stage, "failed", detail=err["message"][:300])
                task.current_agent = None
                await _force_status(ev, task, TaskStatus.FAILED, f"Task failed: {err['message']}")
                await ev.emit(task, "task.failed", err["message"], level="error", stage=task.current_stage,
                              data=err)
                await db.commit()
            return "failed"

        final = await graph.aget_state(config)
        if final.next:
            return "interrupted"
        return final.values.get("workflow_status") or "completed"
