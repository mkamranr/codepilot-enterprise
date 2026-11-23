"""Workflow worker: executes / resumes LangGraph engineering workflows (queue ``workflows``)."""

import logging
from typing import Any

from app.config import get_settings
from app.core.logging import configure_logging
from app.modules.execution.sandbox_manager import CelerySandboxRunner
from app.workers.celery_app import celery_app
from app.workers.runtime import run_job
from app.workflows.deps import WorkflowDeps
from app.workflows.runner import run_workflow

log = logging.getLogger(__name__)
configure_logging()


@celery_app.task(name="workflows.run", acks_late=True)
def run_engineering_workflow(task_id: str, resume: dict[str, Any] | None = None) -> str:
    async def job(sf):
        deps = WorkflowDeps(session_factory=sf, sandbox=CelerySandboxRunner(),
                            psycopg_url=get_settings().psycopg_database_url)
        return await run_workflow(task_id, resume, deps)

    outcome = run_job(job)
    log.info("Workflow job finished", extra={"task_id": task_id, "outcome": outcome})
    return outcome
