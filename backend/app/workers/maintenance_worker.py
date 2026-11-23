"""Maintenance jobs: re-enqueue tasks whose worker died (stale heartbeat) so they resume from checkpoint."""

import logging
from datetime import UTC, datetime, timedelta

from sqlalchemy import or_, select

from app.database.models import EngineeringTask
from app.modules.engineering_tasks.lifecycle import RUNNING, TaskStatus
from app.workers.celery_app import celery_app
from app.workers.runtime import run_job

log = logging.getLogger(__name__)
STALE_AFTER = timedelta(minutes=10)
QUEUED_STALE_AFTER = timedelta(minutes=15)


async def find_stalled(sf, now: datetime | None = None) -> list[str]:
    now = now or datetime.now(UTC)
    running = [s.value for s in RUNNING]
    async with sf() as db:
        q = select(EngineeringTask.id).where(or_(
            (EngineeringTask.status.in_(running)) & (or_(EngineeringTask.heartbeat_at.is_(None),
                                                         EngineeringTask.heartbeat_at < now - STALE_AFTER)),
            (EngineeringTask.status == TaskStatus.QUEUED.value)
            & (EngineeringTask.queued_at < now - QUEUED_STALE_AFTER),
        ))
        return [str(i) for i in (await db.execute(q)).scalars()]


@celery_app.task(name="maintenance.recover_stalled")
def recover_stalled() -> list[str]:
    ids = run_job(find_stalled)
    for task_id in ids:
        # The runner's advisory lock makes this safe even if the original worker is merely slow.
        celery_app.send_task("workflows.run", args=[task_id, None], queue="workflows")
        log.warning("Re-enqueued stalled task", extra={"task_id": task_id})
    return ids
