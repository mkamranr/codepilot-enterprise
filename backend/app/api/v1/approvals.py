import uuid

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.schemas.tasks import approval_out
from app.core.exceptions import NotFoundError
from app.core.permissions import P
from app.database.models import EngineeringTask, TaskApproval, User
from app.database.session import get_db_session, get_session_factory
from app.dependencies import CurrentUser, client_ip, get_dispatcher, require_permission
from app.modules.approvals.service import ApprovalService, Decision
from app.modules.engineering_tasks.events import dispatch_after_commit
from app.modules.engineering_tasks.service import TaskService
from app.modules.gitlab.service import GitLabService

router = APIRouter(prefix="/approvals", tags=["approvals"])


class DecisionBody(BaseModel):
    comment: str | None = Field(None, max_length=10_000)
    edited_plan: dict | None = None


@router.get("")
async def list_approvals(status: str = "pending", current: CurrentUser = Depends(require_permission(P.TASKS_VIEW)),
                         db: AsyncSession = Depends(get_db_session)):
    visible = TaskService(db).visible_tasks_query(current).with_only_columns(EngineeringTask.id)
    q = select(TaskApproval).where(TaskApproval.organization_id == current.org_id,
                                   TaskApproval.task_id.in_(visible))
    if status != "all":
        q = q.where(TaskApproval.status == status)
    rows = (await db.execute(q.order_by(TaskApproval.requested_at.desc()).limit(200))).scalars().all()
    users = {u.id: u.username for u in (await db.execute(
        select(User).where(User.id.in_({a.requested_by for a in rows if a.requested_by})))).scalars()} if rows else {}
    return [approval_out(a, requester=users.get(a.requested_by)) for a in rows]


@router.get("/{approval_id}")
async def get_approval(approval_id: uuid.UUID, current: CurrentUser = Depends(require_permission(P.TASKS_VIEW)),
                       db: AsyncSession = Depends(get_db_session)):
    a = await db.get(TaskApproval, approval_id)
    if a is None or a.organization_id != current.org_id:
        raise NotFoundError("Approval not found.")
    await TaskService(db).get_for_user(current, a.task_id)
    return approval_out(a)


async def _decide(approval_id: uuid.UUID, decision: Decision, body: DecisionBody, request: Request,
                  current: CurrentUser, db: AsyncSession, dispatcher):
    gl = GitLabService(db, get_session_factory())
    approval = await ApprovalService(db).decide(
        approval_id=approval_id, user=current.user, permissions=current.permissions, decision=decision,
        comment=body.comment, edited_plan=body.edited_plan, gitlab_service=gl, ip=client_ip(request))
    task_id = str(approval.task_id)
    resume = {"approval_id": str(approval.id), **(approval.decision_payload or {})}
    dispatch_after_commit(db, lambda: dispatcher.resume(task_id, resume))
    await db.commit()
    return approval_out(approval)


@router.post("/{approval_id}/approve")
async def approve(approval_id: uuid.UUID, request: Request, body: DecisionBody | None = None,
                  current: CurrentUser = Depends(require_permission(P.TASKS_VIEW)),
                  db: AsyncSession = Depends(get_db_session), dispatcher=Depends(get_dispatcher)):
    return await _decide(approval_id, Decision.APPROVE, body or DecisionBody(), request, current, db, dispatcher)


@router.post("/{approval_id}/reject")
async def reject(approval_id: uuid.UUID, request: Request, body: DecisionBody | None = None,
                 current: CurrentUser = Depends(require_permission(P.TASKS_VIEW)),
                 db: AsyncSession = Depends(get_db_session), dispatcher=Depends(get_dispatcher)):
    return await _decide(approval_id, Decision.REJECT, body or DecisionBody(), request, current, db, dispatcher)


@router.post("/{approval_id}/request-changes")
async def request_changes(approval_id: uuid.UUID, body: DecisionBody, request: Request,
                          current: CurrentUser = Depends(require_permission(P.TASKS_VIEW)),
                          db: AsyncSession = Depends(get_db_session), dispatcher=Depends(get_dispatcher)):
    return await _decide(approval_id, Decision.REQUEST_CHANGES, body, request, current, db, dispatcher)
