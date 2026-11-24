"""Index run requests (manual and automatic) and status/history views."""

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ApplicationError
from app.database.models import Project, RepositoryIndex, User
from app.modules.audit.service import record_audit
from app.modules.repository_intelligence.indexer import DONE_STATES, last_completed
from app.modules.repository_intelligence.settings import get_indexing_settings

ACTIVE = ("pending", "running")
STALE_RUN = timedelta(minutes=30)  # an active run with no progress for this long is considered dead


class IndexInProgress(ApplicationError):
    code = "index_in_progress"
    status_code = 409
    message = "An index run for this branch is already in progress."


def run_view(r: RepositoryIndex | None, users: dict[uuid.UUID, str] | None = None) -> dict | None:
    if r is None:
        return None
    stats = r.stats or {}
    return {"id": str(r.id), "branch": r.branch, "status": r.status, "mode": r.mode, "trigger": r.trigger,
            "commit_sha": r.commit_sha, "previous_commit_sha": r.previous_commit_sha, "file_count": r.file_count,
            "symbol_count": r.symbol_count, "chunk_count": r.chunk_count, "embedding_model": r.embedding_model,
            "error": r.error, "stats": {k: v for k, v in stats.items() if k != "embedding_key"},
            "triggered_by": (users or {}).get(r.triggered_by_id) if r.triggered_by_id else None,
            "created_at": r.created_at.isoformat() if r.created_at else None,
            "started_at": r.started_at.isoformat() if r.started_at else None,
            "completed_at": r.completed_at.isoformat() if r.completed_at else None}


async def active_run(db: AsyncSession, project_id: uuid.UUID, branch: str) -> RepositoryIndex | None:
    row = (await db.execute(select(RepositoryIndex).where(
        RepositoryIndex.project_id == project_id, RepositoryIndex.branch == branch,
        RepositoryIndex.status.in_(ACTIVE)).order_by(RepositoryIndex.created_at.desc()).limit(1))).scalar_one_or_none()
    if row is not None and datetime.now(UTC) - row.updated_at > STALE_RUN:
        row.status, row.error = "failed", "Index run stopped responding (worker restart?). Start it again."
        row.completed_at = datetime.now(UTC)
        await db.flush()
        return None
    return row


async def request_index(db: AsyncSession, *, project: Project, user: User, branch: str, full: bool = False,
                        trigger: str = "manual", ip: str | None = None) -> RepositoryIndex:
    settings = await get_indexing_settings(db, project.organization_id)
    if not settings.enabled:
        raise ApplicationError("Repository indexing is disabled by an administrator.", code="indexing_disabled",
                               status_code=409)
    if await active_run(db, project.id, branch):
        raise IndexInProgress()
    run = RepositoryIndex(organization_id=project.organization_id, project_id=project.id, branch=branch,
                          status="pending", mode="full" if full else "incremental", trigger=trigger,
                          triggered_by_id=user.id, stats={"phase": "queued"})
    db.add(run)
    await db.flush()
    if trigger == "manual":
        await record_audit(db, action="repository.index_requested", org_id=project.organization_id, user_id=user.id,
                           resource_type="project", resource_id=project.id, ip_address=ip,
                           metadata={"branch": branch, "mode": run.mode, "index_id": str(run.id)})
    return run


async def history(db: AsyncSession, project_id: uuid.UUID, branch: str | None, limit: int = 30) -> list[dict]:
    q = select(RepositoryIndex).where(RepositoryIndex.project_id == project_id)
    if branch:
        q = q.where(RepositoryIndex.branch == branch)
    rows = list((await db.execute(q.order_by(RepositoryIndex.created_at.desc()).limit(limit))).scalars())
    ids = {r.triggered_by_id for r in rows if r.triggered_by_id}
    users = {u.id: u.username for u in (await db.execute(select(User).where(User.id.in_(ids)))).scalars()} \
        if ids else {}
    return [run_view(r, users) for r in rows]


async def indexed_branches(db: AsyncSession, project_id: uuid.UUID) -> list[str]:
    rows = await db.execute(select(RepositoryIndex.branch, func.max(RepositoryIndex.completed_at)).where(
        RepositoryIndex.project_id == project_id, RepositoryIndex.status.in_(DONE_STATES))
        .group_by(RepositoryIndex.branch).order_by(func.max(RepositoryIndex.completed_at).desc()))
    return [b for b, _ in rows.all()]


async def due_for_refresh(db: AsyncSession, now: datetime | None = None) -> list[tuple[uuid.UUID, str, uuid.UUID]]:
    """(project_id, branch, user_id) of indexes whose org enabled auto-refresh and whose last run is older than
    the interval. The refresh runs as the user who last indexed the branch (per-user GitLab OAuth)."""
    now = now or datetime.now(UTC)
    latest = (select(RepositoryIndex.project_id, RepositoryIndex.branch,
                     func.max(RepositoryIndex.created_at).label("at"))
              .group_by(RepositoryIndex.project_id, RepositoryIndex.branch).subquery())
    rows = (await db.execute(select(RepositoryIndex).join(latest, (RepositoryIndex.project_id == latest.c.project_id)
                                                          & (RepositoryIndex.branch == latest.c.branch)
                                                          & (RepositoryIndex.created_at == latest.c.at)))).scalars()
    out = []
    intervals: dict[uuid.UUID, int] = {}
    for r in rows:
        if r.organization_id not in intervals:
            org_settings = await get_indexing_settings(db, r.organization_id)
            intervals[r.organization_id] = org_settings.auto_refresh_minutes if org_settings.enabled else 0
        minutes = intervals[r.organization_id]
        if not minutes or r.status in ACTIVE or r.triggered_by_id is None:
            continue
        if r.status == "failed" and r.trigger == "auto":
            continue  # don't retry automatic failures forever; a manual run resets this
        if now - r.created_at >= timedelta(minutes=minutes):
            done = await last_completed(db, r.project_id, r.branch)
            if done is not None:
                out.append((r.project_id, r.branch, r.triggered_by_id))
    return out
