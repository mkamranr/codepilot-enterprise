"""Dashboard, activity, notifications, effective policies — all derived from real application data."""

import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.schemas.common import OkResponse, Page
from app.api.schemas.tasks import approval_out, event_out, task_row
from app.core.permissions import P
from app.database.models import (
    EngineeringTask,
    ExecutionProfile,
    MergeRequest,
    Notification,
    Project,
    TaskApproval,
    TaskEvent,
    User,
)
from app.database.session import get_db_session, get_session_factory
from app.dependencies import CurrentUser, get_current_user, require_permission
from app.modules.approvals.policy_engine import PolicyService, describe_policy_for_ui
from app.modules.engineering_tasks.insights import dashboard_insights
from app.modules.engineering_tasks.lifecycle import RUNNING, WAITING, TaskStatus
from app.modules.engineering_tasks.service import TaskService
from app.modules.gitlab.service import GitLabService

router = APIRouter(tags=["overview"])


async def _usernames(db: AsyncSession, ids) -> dict:
    ids = {i for i in ids if i}
    if not ids:
        return {}
    return {u.id: u.username for u in (await db.execute(select(User).where(User.id.in_(ids)))).scalars()}


@router.get("/dashboard/summary")
async def dashboard(period: str = Query("7d", pattern="^(7d|30d|90d)$"),
                    current: CurrentUser = Depends(require_permission(P.TASKS_VIEW)),
                    db: AsyncSession = Depends(get_db_session)):
    visible = TaskService(db).visible_tasks_query(current).subquery()
    counts = dict((await db.execute(select(visible.c.status, func.count()).group_by(visible.c.status))).all())
    total = sum(counts.values())
    running = sum(counts.get(s.value, 0) for s in RUNNING) + counts.get(TaskStatus.QUEUED.value, 0)
    waiting = sum(counts.get(s.value, 0) for s in WAITING)
    completed = counts.get(TaskStatus.COMPLETED.value, 0)
    failed = counts.get(TaskStatus.FAILED.value, 0)
    mrs = (await db.execute(select(func.count()).select_from(MergeRequest)
                            .where(MergeRequest.task_id.in_(select(visible.c.id))))).scalar_one()
    task_ids = select(visible.c.id)

    recent = (await db.execute(select(EngineeringTask).where(EngineeringTask.id.in_(task_ids))
                               .order_by(EngineeringTask.updated_at.desc()).limit(8))).scalars().all()
    active = (await db.execute(select(EngineeringTask).where(
        EngineeringTask.id.in_(task_ids),
        EngineeringTask.status.in_([s.value for s in RUNNING] + [TaskStatus.QUEUED.value]))
        .order_by(EngineeringTask.updated_at.desc()).limit(8))).scalars().all()
    approvals = (await db.execute(select(TaskApproval).where(
        TaskApproval.task_id.in_(task_ids), TaskApproval.status == "pending")
        .order_by(TaskApproval.requested_at.desc()).limit(8))).scalars().all()
    activity = (await db.execute(select(TaskEvent).where(
        TaskEvent.task_id.in_(task_ids),
        TaskEvent.event_type.in_(["task.created", "task.status_changed", "approval.resolved", "agent.completed",
                                  "merge_request.created", "test.completed", "review.completed", "agent.failed"]))
        .order_by(TaskEvent.created_at.desc()).limit(12))).scalars().all()
    per_project = (await db.execute(
        select(Project.id, Project.path_with_namespace, func.count(), visible.c.status)
        .join(visible, visible.c.project_id == Project.id)
        .group_by(Project.id, Project.path_with_namespace, visible.c.status))).all()
    projects: dict = {}
    for pid, path, cnt, status in per_project:
        entry = projects.setdefault(str(pid), {"project_id": str(pid), "project": path, "total": 0, "active": 0,
                                               "completed": 0, "failed": 0})
        entry["total"] += cnt
        if status == TaskStatus.COMPLETED.value:
            entry["completed"] += cnt
        elif status == TaskStatus.FAILED.value:
            entry["failed"] += cnt
        elif status not in (TaskStatus.CANCELLED.value, TaskStatus.DRAFT.value):
            entry["active"] += cnt
    users = await _usernames(db, [t.user_id for t in recent + active])
    titles = {t.id: t.title for t in recent + active}
    missing = {e.task_id for e in activity} - set(titles)
    if missing:
        titles.update({t.id: t.title for t in (await db.execute(
            select(EngineeringTask).where(EngineeringTask.id.in_(missing)))).scalars()})
    finished = completed + failed
    return {
        "metrics": {"total_tasks": total, "active_tasks": running, "awaiting_approval": waiting,
                    "completed": completed, "failed": failed, "merge_requests": mrs,
                    "success_rate": round(completed / finished * 100, 1) if finished else None},
        "recent_tasks": [task_row(t, users.get(t.user_id)) for t in recent],
        "active_executions": [task_row(t, users.get(t.user_id)) for t in active],
        "pending_approvals": [approval_out(a) for a in approvals],
        "recent_activity": [{**event_out(e), "task_title": titles.get(e.task_id)} for e in activity],
        "project_activity": sorted(projects.values(), key=lambda p: -p["total"])[:8],
        **await dashboard_insights(db, current, period),
    }


@router.get("/activity")
async def activity(project_id: uuid.UUID | None = None, task_id: uuid.UUID | None = None,
                   user_id: uuid.UUID | None = None, agent: str | None = None, event_type: str | None = None,
                   date_from: datetime | None = None, date_to: datetime | None = None,
                   page: int = Query(1, ge=1), per_page: int = Query(50, ge=1, le=200),
                   current: CurrentUser = Depends(require_permission(P.TASKS_VIEW)),
                   db: AsyncSession = Depends(get_db_session)):
    visible = TaskService(db).visible_tasks_query(current)
    if project_id:
        visible = visible.where(EngineeringTask.project_id == project_id)
    if user_id:
        visible = visible.where(EngineeringTask.user_id == user_id)
    q = select(TaskEvent).where(TaskEvent.task_id.in_(visible.with_only_columns(EngineeringTask.id)),
                                TaskEvent.event_type != "task.progress_updated")
    if task_id:
        q = q.where(TaskEvent.task_id == task_id)
    if agent:
        q = q.where(TaskEvent.agent == agent)
    if event_type:
        q = q.where(TaskEvent.event_type.in_(event_type.split(",")))
    if date_from:
        q = q.where(TaskEvent.created_at >= date_from)
    if date_to:
        q = q.where(TaskEvent.created_at <= date_to)
    total = (await db.execute(select(func.count()).select_from(q.subquery()))).scalar_one()
    rows = (await db.execute(q.order_by(TaskEvent.created_at.desc()).offset((page - 1) * per_page)
                             .limit(per_page))).scalars().all()
    tasks = {t.id: t for t in (await db.execute(select(EngineeringTask).where(
        EngineeringTask.id.in_({e.task_id for e in rows})))).scalars()} if rows else {}
    actors = await _usernames(db, [e.actor_user_id for e in rows])
    items = []
    for e in rows:
        t = tasks.get(e.task_id)
        items.append({**event_out(e), "task_title": t.title if t else None,
                      "project": t.project.path_with_namespace if t else None,
                      "actor": actors.get(e.actor_user_id)})
    return Page(items=items, total=total, page=page, per_page=per_page,
                next_page=page + 1 if page * per_page < total else None)


@router.get("/notifications")
async def notifications(current: CurrentUser = Depends(get_current_user), db: AsyncSession = Depends(get_db_session)):
    rows = (await db.execute(select(Notification).where(Notification.user_id == current.id)
                             .order_by(Notification.created_at.desc()).limit(50))).scalars().all()
    unread = (await db.execute(select(func.count()).select_from(Notification).where(
        Notification.user_id == current.id, Notification.read_at.is_(None)))).scalar_one()
    return {"unread": unread, "items": [{"id": str(n.id), "type": n.type, "title": n.title, "body": n.body,
                                         "link": n.link, "read": n.read_at is not None,
                                         "created_at": n.created_at.isoformat()} for n in rows]}


@router.post("/notifications/read-all", response_model=OkResponse)
async def read_all(current: CurrentUser = Depends(get_current_user), db: AsyncSession = Depends(get_db_session)):
    rows = (await db.execute(select(Notification).where(Notification.user_id == current.id,
                                                        Notification.read_at.is_(None)))).scalars()
    now = datetime.now(UTC)
    for n in rows:
        n.read_at = now
    return OkResponse()


@router.get("/policies/effective")
async def effective_policies(gitlab_project_id: int | None = None,
                             current: CurrentUser = Depends(require_permission(P.TASKS_CREATE)),
                             db: AsyncSession = Depends(get_db_session)):
    project_id = None
    if gitlab_project_id is not None:
        project, _, _ = await GitLabService(db, get_session_factory()).fetch_project(current.user, gitlab_project_id)
        project_id = project.id
    svc = PolicyService(db)
    wf, sec = await svc.workflow(current.org_id, project_id), await svc.security(current.org_id, project_id)
    profiles = (await db.execute(select(ExecutionProfile).where(
        ExecutionProfile.organization_id == current.org_id, ExecutionProfile.enabled.is_(True))
        .order_by(ExecutionProfile.name))).scalars()
    return {**describe_policy_for_ui(wf, sec, current.permissions),
            "execution_profiles": [{"id": str(p.id), "name": p.name, "language": p.language} for p in profiles]}
