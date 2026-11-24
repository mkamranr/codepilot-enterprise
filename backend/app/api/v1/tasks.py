import asyncio
import json
import uuid

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sse_starlette.sse import EventSourceResponse

from app.api.schemas.common import Page
from app.api.schemas.tasks import (
    agent_exec_out,
    approval_out,
    change_out,
    event_out,
    review_out,
    task_out,
    task_row,
    test_run_out,
)
from app.core.events import TASK_CHANNEL
from app.core.exceptions import NotFoundError
from app.core.permissions import P
from app.core.rate_limit import rate_limit
from app.database.models import (
    AgentExecution,
    CodeChange,
    CodeReview,
    EngineeringTask,
    MergeRequest,
    TaskApproval,
    TaskArtifact,
    TaskEvent,
    TestRun,
    User,
)
from app.database.session import get_db_session, get_session_factory
from app.dependencies import CurrentUser, client_ip, get_dispatcher, require_permission
from app.modules.engineering_tasks.service import TaskCreate, TaskService, TaskUpdate

router = APIRouter(prefix="/tasks", tags=["tasks"])


async def _full(db: AsyncSession, task: EngineeringTask) -> dict:
    await db.refresh(task, attribute_names=["project"])
    creator = await db.get(User, task.user_id)
    pending = (await db.execute(select(TaskApproval).where(
        TaskApproval.task_id == task.id, TaskApproval.status == "pending")
        .order_by(TaskApproval.requested_at.desc()).limit(1))).scalar_one_or_none()
    mr = (await db.execute(select(MergeRequest).where(MergeRequest.task_id == task.id))).scalar_one_or_none()
    return task_out(task, creator=creator.username if creator else None, pending=pending, mr=mr)


@router.post("", status_code=201, dependencies=[rate_limit("30/minute", "tasks.create")])
async def create_task(body: TaskCreate, request: Request,
                      current: CurrentUser = Depends(require_permission(P.TASKS_CREATE)),
                      db: AsyncSession = Depends(get_db_session), dispatcher=Depends(get_dispatcher)):
    task = await TaskService(db, dispatcher).create(current, body, client_ip(request))
    await db.commit()
    return await _full(db, task)


@router.get("")
async def list_tasks(status: str | None = None, project_id: uuid.UUID | None = None, mine: bool = False,
                     task_type: str | None = Query(None, max_length=50),
                     search: str | None = Query(None, max_length=200), page: int = Query(1, ge=1),
                     per_page: int = Query(20, ge=1, le=100),
                     current: CurrentUser = Depends(require_permission(P.TASKS_VIEW)),
                     db: AsyncSession = Depends(get_db_session)):
    q = TaskService(db).visible_tasks_query(current)
    if status:
        q = q.where(EngineeringTask.status.in_(status.split(",")))
    if project_id:
        q = q.where(EngineeringTask.project_id == project_id)
    if mine:
        q = q.where(EngineeringTask.user_id == current.id)
    if task_type:
        q = q.where(EngineeringTask.task_type == task_type)
    if search:
        q = q.where(EngineeringTask.title.ilike(f"%{search}%"))
    total = (await db.execute(select(func.count()).select_from(q.subquery()))).scalar_one()
    rows = (await db.execute(q.order_by(EngineeringTask.updated_at.desc())
                             .offset((page - 1) * per_page).limit(per_page))).scalars().all()
    users = {u.id: u.username for u in (await db.execute(
        select(User).where(User.id.in_({t.user_id for t in rows})))).scalars()} if rows else {}
    return Page(items=[task_row(t, users.get(t.user_id)) for t in rows], total=total, page=page, per_page=per_page,
                next_page=page + 1 if page * per_page < total else None)


async def _task(db, current, task_id) -> EngineeringTask:
    return await TaskService(db).get_for_user(current, task_id)


@router.get("/{task_id}")
async def get_task(task_id: uuid.UUID, current: CurrentUser = Depends(require_permission(P.TASKS_VIEW)),
                   db: AsyncSession = Depends(get_db_session)):
    return await _full(db, await _task(db, current, task_id))


@router.patch("/{task_id}")
async def update_task(task_id: uuid.UUID, body: TaskUpdate,
                      current: CurrentUser = Depends(require_permission(P.TASKS_CREATE)),
                      db: AsyncSession = Depends(get_db_session)):
    svc = TaskService(db)
    task = await svc.update(current, await svc.get_for_user(current, task_id), body)
    await db.commit()
    return await _full(db, task)


@router.post("/{task_id}/start")
async def start_task(task_id: uuid.UUID, current: CurrentUser = Depends(require_permission(P.TASKS_CREATE)),
                     db: AsyncSession = Depends(get_db_session), dispatcher=Depends(get_dispatcher)):
    svc = TaskService(db, dispatcher)
    task = await svc.get_for_user(current, task_id)
    await svc.start(current, task)
    await db.commit()
    return await _full(db, task)


@router.post("/{task_id}/cancel")
async def cancel_task(task_id: uuid.UUID, request: Request,
                      current: CurrentUser = Depends(require_permission(P.TASKS_CANCEL)),
                      db: AsyncSession = Depends(get_db_session)):
    svc = TaskService(db)
    task = await svc.get_for_user(current, task_id)
    await svc.cancel(current, task, client_ip(request))
    await db.commit()
    return await _full(db, task)


@router.post("/{task_id}/retry")
async def retry_task(task_id: uuid.UUID, request: Request,
                     current: CurrentUser = Depends(require_permission(P.TASKS_CREATE)),
                     db: AsyncSession = Depends(get_db_session), dispatcher=Depends(get_dispatcher)):
    svc = TaskService(db, dispatcher)
    task = await svc.get_for_user(current, task_id)
    await svc.retry(current, task, client_ip(request))
    await db.commit()
    return await _full(db, task)


@router.get("/{task_id}/events")
async def task_events(task_id: uuid.UUID, after: int = Query(0, ge=0), limit: int = Query(500, ge=1, le=2000),
                      current: CurrentUser = Depends(require_permission(P.TASKS_VIEW)),
                      db: AsyncSession = Depends(get_db_session)):
    await _task(db, current, task_id)
    rows = (await db.execute(select(TaskEvent).where(TaskEvent.task_id == task_id, TaskEvent.sequence > after)
                             .order_by(TaskEvent.sequence).limit(limit))).scalars()
    return [event_out(e) for e in rows]


@router.get("/{task_id}/logs")
async def task_logs(task_id: uuid.UUID, search: str | None = Query(None, max_length=200),
                    level: str | None = None, agent: str | None = None,
                    current: CurrentUser = Depends(require_permission(P.TASKS_VIEW)),
                    db: AsyncSession = Depends(get_db_session)):
    await _task(db, current, task_id)
    q = select(TaskEvent).where(TaskEvent.task_id == task_id)
    if search:
        q = q.where(TaskEvent.message.ilike(f"%{search}%"))
    if level:
        q = q.where(TaskEvent.level.in_(level.split(",")))
    if agent:
        q = q.where(TaskEvent.agent == agent)
    rows = (await db.execute(q.order_by(TaskEvent.sequence).limit(5000))).scalars()
    return [event_out(e) for e in rows]


@router.get("/{task_id}/events/stream")
async def stream_events(task_id: uuid.UUID, request: Request, after: int | None = Query(None, ge=0),
                        current: CurrentUser = Depends(require_permission(P.TASKS_VIEW)),
                        db: AsyncSession = Depends(get_db_session)):
    """SSE delivery of persisted task events. Resumable via Last-Event-ID (= event sequence)."""
    await _task(db, current, task_id)
    header = request.headers.get("last-event-id")
    last = int(header) if header and header.isdigit() else (after or 0)
    return EventSourceResponse(
        iter_task_events(get_session_factory(), request.app.state.redis, task_id, last, request.is_disconnected),
        ping=15, headers={"X-Accel-Buffering": "no"})


async def iter_task_events(sf, redis, task_id: uuid.UUID, last: int, is_disconnected, poll_seconds: float = 2.0):
    """Yield persisted events after ``last``; Redis pub/sub only shortens the wait between DB polls."""
    pubsub = None
    if redis is not None:
        try:
            pubsub = redis.pubsub()
            await pubsub.subscribe(TASK_CHANNEL.format(task_id=task_id))
        except Exception:
            pubsub = None
    try:
        while not await is_disconnected():
            async with sf() as s:
                rows = (await s.execute(select(TaskEvent).where(
                    TaskEvent.task_id == task_id, TaskEvent.sequence > last)
                    .order_by(TaskEvent.sequence).limit(200))).scalars().all()
            for e in rows:
                last = e.sequence
                # unnamed SSE events: browsers deliver them to EventSource.onmessage; the type is in the payload
                yield {"id": str(e.sequence), "data": json.dumps(event_out(e))}
            if rows:
                continue
            if pubsub is not None:
                try:
                    await pubsub.get_message(ignore_subscribe_messages=True, timeout=poll_seconds)
                except Exception:
                    await asyncio.sleep(poll_seconds)
            else:
                await asyncio.sleep(poll_seconds)
    finally:
        if pubsub is not None:
            try:
                await pubsub.aclose()
            except Exception:  # noqa: S110 - best-effort cleanup of a closed stream
                pass


@router.get("/{task_id}/artifacts")
async def artifacts(task_id: uuid.UUID, current: CurrentUser = Depends(require_permission(P.TASKS_VIEW)),
                    db: AsyncSession = Depends(get_db_session)):
    await _task(db, current, task_id)
    rows = (await db.execute(select(TaskArtifact).where(TaskArtifact.task_id == task_id)
                             .order_by(TaskArtifact.kind, TaskArtifact.iteration))).scalars()
    latest: dict[str, dict] = {}
    for a in rows:
        latest[a.kind] = {"kind": a.kind, "iteration": a.iteration, "content": a.content,
                          "updated_at": a.updated_at.isoformat()}
    return latest


@router.get("/{task_id}/plan")
async def plan(task_id: uuid.UUID, current: CurrentUser = Depends(require_permission(P.TASKS_VIEW)),
               db: AsyncSession = Depends(get_db_session)):
    await _task(db, current, task_id)
    versions = (await db.execute(select(TaskArtifact).where(
        TaskArtifact.task_id == task_id, TaskArtifact.kind == "implementation_plan")
        .order_by(TaskArtifact.iteration.desc()))).scalars().all()
    approvals = (await db.execute(select(TaskApproval).where(
        TaskApproval.task_id == task_id, TaskApproval.approval_type == "implementation_plan")
        .order_by(TaskApproval.requested_at.desc()))).scalars().all()
    return {
        "plan": versions[0].content if versions else None,
        "version": versions[0].iteration if versions else None,
        "versions": [{"version": v.iteration, "updated_at": v.updated_at.isoformat()} for v in versions],
        "approvals": [approval_out(a, include_task=False) for a in approvals],
    }


@router.get("/{task_id}/changes")
async def changes(task_id: uuid.UUID, iteration: int | None = None,
                  current: CurrentUser = Depends(require_permission(P.TASKS_VIEW)),
                  db: AsyncSession = Depends(get_db_session)):
    await _task(db, current, task_id)
    iterations = sorted({i for (i,) in (await db.execute(
        select(CodeChange.iteration).where(CodeChange.task_id == task_id).distinct())).all()})
    it = iteration or (iterations[-1] if iterations else None)
    rows = (await db.execute(select(CodeChange).where(CodeChange.task_id == task_id, CodeChange.iteration == it)
                             .order_by(CodeChange.file_path))).scalars() if it else []
    files = [change_out(c) for c in rows]
    return {"iterations": iterations, "iteration": it, "files": files,
            "totals": {"files": len(files), "additions": sum(f["additions"] for f in files),
                       "deletions": sum(f["deletions"] for f in files)}}


@router.get("/{task_id}/changes/{change_id}")
async def change_detail(task_id: uuid.UUID, change_id: uuid.UUID,
                        current: CurrentUser = Depends(require_permission(P.TASKS_VIEW)),
                        db: AsyncSession = Depends(get_db_session)):
    await _task(db, current, task_id)
    c = await db.get(CodeChange, change_id)
    if c is None or c.task_id != task_id:
        raise NotFoundError("Change not found.")
    return change_out(c, include_content=True)


@router.get("/{task_id}/tests")
async def tests(task_id: uuid.UUID, current: CurrentUser = Depends(require_permission(P.TASKS_VIEW)),
                db: AsyncSession = Depends(get_db_session)):
    await _task(db, current, task_id)
    rows = (await db.execute(select(TestRun).where(TestRun.task_id == task_id)
                             .order_by(TestRun.iteration.desc(), TestRun.created_at))).scalars()
    return [test_run_out(r) for r in rows]


@router.get("/{task_id}/review")
async def review(task_id: uuid.UUID, current: CurrentUser = Depends(require_permission(P.REVIEWS_VIEW)),
                 db: AsyncSession = Depends(get_db_session)):
    await _task(db, current, task_id)
    rows = (await db.execute(select(CodeReview).where(CodeReview.task_id == task_id)
                             .order_by(CodeReview.iteration.desc()))).scalars().all()
    return {"latest": review_out(rows[0]) if rows else None,
            "history": [{"iteration": r.iteration, "status": r.status, "findings_count": r.findings_count,
                         "created_at": r.created_at.isoformat()} for r in rows]}


@router.get("/{task_id}/agents")
async def agents(task_id: uuid.UUID, current: CurrentUser = Depends(require_permission(P.TASKS_VIEW)),
                 db: AsyncSession = Depends(get_db_session)):
    await _task(db, current, task_id)
    rows = (await db.execute(select(AgentExecution).where(AgentExecution.task_id == task_id)
                             .order_by(AgentExecution.started_at))).scalars()
    return [agent_exec_out(x) for x in rows]


@router.get("/{task_id}/merge-request")
async def merge_request(task_id: uuid.UUID, current: CurrentUser = Depends(require_permission(P.TASKS_VIEW)),
                        db: AsyncSession = Depends(get_db_session)):
    await _task(db, current, task_id)
    from app.api.schemas.tasks import mr_out

    mr = (await db.execute(select(MergeRequest).where(MergeRequest.task_id == task_id))).scalar_one_or_none()
    return mr_out(mr) if mr else None
