"""Repository intelligence endpoints.

Repository summaries are produced by the Repository Analyzer during tasks. Persistent semantic indexing
(Qdrant) is not part of this release: those endpoints report the feature as unavailable instead of
pretending to work (spec §27).
"""

import uuid

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ApplicationError, NotFoundError
from app.core.permissions import P
from app.database.models import EngineeringTask, Project, TaskArtifact
from app.database.session import get_db_session, get_session_factory
from app.dependencies import CurrentUser, require_permission
from app.modules.gitlab.service import GitLabService

router = APIRouter(prefix="/projects", tags=["repository-intelligence"])


class FeatureUnavailable(ApplicationError):
    code = "feature_unavailable"
    status_code = 501
    message = "Persistent semantic repository indexing is not available in this release."


async def _project(db, current, project_id) -> Project:
    p = await db.get(Project, project_id)
    if p is None or p.organization_id != current.org_id:
        raise NotFoundError("Project not found.")
    await GitLabService(db, get_session_factory()).ensure_access(current.user, p)
    return p


@router.get("/{project_id}/repository-summary")
async def repository_summary(project_id: uuid.UUID, current: CurrentUser = Depends(require_permission(P.PROJECTS_VIEW)),
                             db: AsyncSession = Depends(get_db_session)):
    await _project(db, current, project_id)
    row = (await db.execute(
        select(TaskArtifact, EngineeringTask.base_branch, EngineeringTask.id)
        .join(EngineeringTask, EngineeringTask.id == TaskArtifact.task_id)
        .where(EngineeringTask.project_id == project_id, TaskArtifact.kind == "repository_analysis")
        .order_by(TaskArtifact.updated_at.desc()).limit(1))).first()
    if row is None:
        return {"available": False, "message": "No repository analysis yet. It is produced by the first "
                                               "engineering task on this project."}
    art, branch, task_id = row
    return {"available": True, "branch": branch, "task_id": str(task_id), "analysis": art.content,
            "generated_at": art.updated_at.isoformat()}


@router.get("/{project_id}/index/status")
async def index_status(project_id: uuid.UUID, current: CurrentUser = Depends(require_permission(P.PROJECTS_VIEW)),
                       db: AsyncSession = Depends(get_db_session)):
    await _project(db, current, project_id)
    return {"available": False, "status": "unavailable",
            "message": "Semantic indexing is planned for a later release. Agents currently use on-demand "
                       "keyword and symbol retrieval over the task workspace."}


@router.post("/{project_id}/index")
async def start_index(project_id: uuid.UUID, current: CurrentUser = Depends(require_permission(P.PROJECTS_MANAGE))):
    raise FeatureUnavailable()


@router.post("/{project_id}/search")
async def search(project_id: uuid.UUID, current: CurrentUser = Depends(require_permission(P.PROJECTS_VIEW))):
    raise FeatureUnavailable()
