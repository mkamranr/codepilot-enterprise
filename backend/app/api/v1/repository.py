"""Repository intelligence endpoints (spec §16.5): indexing, status, history, search, symbols, dependencies,
repository summary.

Every endpoint first verifies - with the caller's own GitLab token - that the caller can read the project, so
index content is only ever served to users who could read the repository in GitLab.
"""

import uuid

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ApplicationError, NotFoundError
from app.core.permissions import P
from app.core.rate_limit import rate_limit
from app.database.models import EngineeringTask, Project, TaskArtifact
from app.database.session import get_db_session, get_session_factory
from app.dependencies import CurrentUser, client_ip, get_dispatcher, require_permission
from app.modules.gitlab.service import GitLabService
from app.modules.repository_intelligence.indexer import last_completed
from app.modules.repository_intelligence.search import MODES, RepositorySearch
from app.modules.repository_intelligence.service import (
    active_run,
    history,
    indexed_branches,
    request_index,
    run_view,
)
from app.modules.repository_intelligence.settings import get_indexing_settings

router = APIRouter(prefix="/projects", tags=["repository-intelligence"])
VIEW = Depends(require_permission(P.PROJECTS_VIEW))


class IndexNotReady(ApplicationError):
    code = "index_not_ready"
    status_code = 409
    message = "This branch has not been indexed yet. Start indexing first."


async def _project(db, current, project_id) -> Project:
    p = await db.get(Project, project_id)
    if p is None or p.organization_id != current.org_id:
        raise NotFoundError("Project not found.")
    await GitLabService(db, get_session_factory()).ensure_access(current.user, p)
    return p


def _branch(project: Project, branch: str | None) -> str:
    return (branch or project.default_branch or "main").strip()


async def _indexed(db, project: Project, branch: str):
    done = await last_completed(db, project.id, branch)
    if done is None:
        raise IndexNotReady()
    return done


class IndexRequest(BaseModel):
    branch: str | None = Field(None, max_length=255)
    full: bool = False


@router.post("/{project_id}/index", status_code=202, dependencies=[rate_limit("10/minute", "repository.index")])
async def start_index(project_id: uuid.UUID, body: IndexRequest, request: Request,
                      current: CurrentUser = Depends(require_permission(P.PROJECTS_VIEW, P.TASKS_CREATE)),
                      db: AsyncSession = Depends(get_db_session), dispatcher=Depends(get_dispatcher)):
    project = await _project(db, current, project_id)
    run = await request_index(db, project=project, user=current.user, branch=_branch(project, body.branch),
                              full=body.full, ip=client_ip(request))
    await db.commit()  # the worker must see the row
    dispatcher.index(str(run.id))
    return run_view(run, {current.id: current.user.username})


@router.get("/{project_id}/index/status")
async def index_status(project_id: uuid.UUID, branch: str | None = None, current: CurrentUser = VIEW,
                       db: AsyncSession = Depends(get_db_session)):
    project = await _project(db, current, project_id)
    b = _branch(project, branch)
    settings = await get_indexing_settings(db, current.org_id)
    semantic, model, reason = await RepositorySearch(db).semantic_status(current.org_id)
    runs = await history(db, project.id, b, limit=1)
    done = await last_completed(db, project.id, b)
    current_run = await active_run(db, project.id, b)
    return {"available": True, "enabled": settings.enabled, "branch": b,
            "indexed_branches": await indexed_branches(db, project.id),
            "semantic": {"enabled": semantic, "model": model, "reason": reason},
            "auto_refresh_minutes": settings.auto_refresh_minutes,
            "current": run_view(current_run), "latest": runs[0] if runs else None, "indexed": run_view(done)}


@router.get("/{project_id}/index/history")
async def index_history(project_id: uuid.UUID, branch: str | None = None, limit: int = Query(30, ge=1, le=200),
                        current: CurrentUser = VIEW, db: AsyncSession = Depends(get_db_session)):
    project = await _project(db, current, project_id)
    return {"items": await history(db, project.id, branch, limit)}


class SearchRequest(BaseModel):
    query: str = Field("", max_length=2000)
    mode: str = Field("hybrid", pattern="^(" + "|".join(MODES) + ")$")
    branch: str | None = Field(None, max_length=255)
    limit: int = Field(20, ge=1, le=100)
    language: str | None = Field(None, max_length=50)
    path_prefix: str | None = Field(None, max_length=1000)
    kind: str | None = Field(None, max_length=30)


@router.post("/{project_id}/search", dependencies=[rate_limit("120/minute", "repository.search")])
async def search(project_id: uuid.UUID, body: SearchRequest, current: CurrentUser = VIEW,
                 db: AsyncSession = Depends(get_db_session)):
    project = await _project(db, current, project_id)
    b = _branch(project, body.branch)
    done = await _indexed(db, project, b)
    svc = RepositorySearch(db)
    semantic, _, reason = await svc.semantic_status(current.org_id)
    if body.mode == "semantic" and not semantic:
        raise ApplicationError(reason or "Semantic search is not available.", code="semantic_unavailable",
                               status_code=409)
    hits = await svc.search(current.org_id, project.id, b, body.query, mode=body.mode, limit=body.limit,
                            language=body.language, path_prefix=body.path_prefix, kind=body.kind)
    return {"branch": b, "commit_sha": done.commit_sha, "indexed_at": done.completed_at.isoformat(),
            "mode": body.mode, "semantic_enabled": semantic, "items": [h.as_dict() for h in hits]}


@router.get("/{project_id}/symbols")
async def symbols(project_id: uuid.UUID, q: str = Query("", max_length=500), kind: str | None = None,
                  branch: str | None = None, path_prefix: str | None = None, limit: int = Query(50, ge=1, le=500),
                  current: CurrentUser = VIEW, db: AsyncSession = Depends(get_db_session)):
    project = await _project(db, current, project_id)
    b = _branch(project, branch)
    done = await _indexed(db, project, b)
    hits = await RepositorySearch(db).symbols(project.id, b, q, limit, kind=kind, path_prefix=path_prefix)
    return {"branch": b, "commit_sha": done.commit_sha,
            "items": [{"name": h.symbol_name, "kind": h.chunk_type, "path": h.path, "line": h.start_line,
                       "end_line": h.end_line} for h in hits]}


@router.get("/{project_id}/dependencies")
async def dependencies(project_id: uuid.UUID, path: str = Query(..., min_length=1, max_length=2000),
                       branch: str | None = None, current: CurrentUser = VIEW,
                       db: AsyncSession = Depends(get_db_session)):
    project = await _project(db, current, project_id)
    b = _branch(project, branch)
    done = await _indexed(db, project, b)
    return {"branch": b, "commit_sha": done.commit_sha,
            **await RepositorySearch(db).dependencies(project.id, b, path.strip().lstrip("/"))}


@router.get("/{project_id}/repository-summary")
async def repository_summary(project_id: uuid.UUID, branch: str | None = None, current: CurrentUser = VIEW,
                             db: AsyncSession = Depends(get_db_session)):
    project = await _project(db, current, project_id)
    b = _branch(project, branch)
    done = await last_completed(db, project.id, b)
    row = (await db.execute(
        select(TaskArtifact, EngineeringTask.base_branch, EngineeringTask.id)
        .join(EngineeringTask, EngineeringTask.id == TaskArtifact.task_id)
        .where(EngineeringTask.project_id == project_id, TaskArtifact.kind == "repository_analysis")
        .order_by(TaskArtifact.updated_at.desc()).limit(1))).first()
    analysis = None
    if row is not None:
        art, a_branch, task_id = row
        analysis = {"branch": a_branch, "task_id": str(task_id), "content": art.content,
                    "generated_at": art.updated_at.isoformat()}
    return {"available": done is not None or analysis is not None, "branch": b,
            "index": {"commit_sha": done.commit_sha, "completed_at": done.completed_at.isoformat(),
                      "summary": done.summary} if done else None,
            "analysis": analysis,
            "message": None if done or analysis else "Index this branch to generate a repository summary."}
