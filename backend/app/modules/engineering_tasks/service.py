"""Engineering task management (creation, access control, lifecycle commands)."""

import uuid
from datetime import UTC, datetime

from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AuthorizationError, ConflictError, NotFoundError, ValidationError
from app.core.permissions import GITLAB_DEVELOPER, GITLAB_READ, P
from app.database.models import EngineeringTask, ExecutionProfile, ProjectAccess, TaskApproval
from app.database.session import get_session_factory
from app.dependencies import CurrentUser
from app.modules.approvals.policy_engine import PolicyService, TaskExecutionOptions, TaskType, resolve_task_settings
from app.modules.audit.service import record_audit
from app.modules.engineering_tasks.events import TaskEventService, dispatch_after_commit
from app.modules.engineering_tasks.lifecycle import ACTIVE, RUNNING, WAITING, TaskStatus
from app.modules.gitlab.service import GitLabService


async def general_settings(db: AsyncSession, org_id) -> dict:
    from app.database.models import SystemSettings

    row = (await db.execute(select(SystemSettings).where(SystemSettings.organization_id == org_id))
           ).scalar_one_or_none()
    return (row.settings or {}) if row else {}

class TaskCreate(BaseModel):
    gitlab_project_id: int
    instance_id: uuid.UUID | None = None
    task_type: TaskType = TaskType.BUG_FIX
    issue_iid: int | None = None
    title: str = Field(..., min_length=3, max_length=500)
    description: str = Field("", max_length=50_000)
    expected_outcome: str | None = Field(None, max_length=10_000)
    additional_instructions: str | None = Field(None, max_length=10_000)
    acceptance_criteria: list[str] = Field(default_factory=list, max_length=50)
    base_branch: str | None = Field(None, max_length=255)
    options: TaskExecutionOptions = Field(default_factory=TaskExecutionOptions)
    submit: bool = True


class TaskUpdate(BaseModel):
    title: str | None = Field(None, min_length=3, max_length=500)
    description: str | None = Field(None, max_length=50_000)
    expected_outcome: str | None = None
    additional_instructions: str | None = None
    acceptance_criteria: list[str] | None = None


class TaskService:
    def __init__(self, db: AsyncSession, dispatcher=None) -> None:
        self.db = db
        self.dispatcher = dispatcher
        self.gitlab = GitLabService(db, get_session_factory())
        self.events = TaskEventService(db)

    # ------------------------------------------------------------------ access
    async def get_for_user(self, current: CurrentUser, task_id: uuid.UUID, *,
                           min_level: int = GITLAB_READ) -> EngineeringTask:
        task = await self.db.get(EngineeringTask, task_id)
        if task is None or task.organization_id != current.org_id:
            raise NotFoundError("Task not found.")
        current.require(P.TASKS_VIEW)
        # Viewing a task exposes repository content: the viewer must be able to read the project in GitLab.
        await self.gitlab.ensure_access(current.user, task.project, min_level)
        return task

    def visible_tasks_query(self, current: CurrentUser):
        q = select(EngineeringTask).where(EngineeringTask.organization_id == current.org_id)
        readable = select(ProjectAccess.project_id).where(ProjectAccess.user_id == current.id,
                                                          ProjectAccess.access_level >= GITLAB_READ)
        if current.has(P.TASKS_VIEW_ALL):
            return q.where(EngineeringTask.project_id.in_(readable) | (EngineeringTask.user_id == current.id))
        return q.where(or_(EngineeringTask.user_id == current.id, EngineeringTask.project_id.in_(readable)))

    # ------------------------------------------------------------------ create
    async def create(self, current: CurrentUser, body: TaskCreate, ip: str | None = None) -> EngineeringTask:
        current.require(P.TASKS_CREATE)
        project, data, level = await self.gitlab.fetch_project(current.user, body.gitlab_project_id, body.instance_id)
        if level < GITLAB_DEVELOPER:
            raise AuthorizationError("Creating engineering tasks requires at least Developer access in GitLab.",
                                     code="gitlab_access_insufficient")
        instance = await self.gitlab.primary_instance(current.org_id, project.instance_id)
        base_branch = body.base_branch or data.get("default_branch")
        if not base_branch:
            raise ValidationError("The repository has no default branch; select a base branch.")
        issue_title = issue_url = None
        async with self.gitlab.client_for(current.user, instance) as gl:
            if await gl.get_branch(project.gitlab_project_id, base_branch) is None:
                raise ValidationError(f"Base branch '{base_branch}' does not exist.", code="branch_not_found")
            if body.issue_iid is not None:
                issue = await gl.get_issue(project.gitlab_project_id, body.issue_iid)
                issue_title, issue_url = issue["title"], issue.get("web_url")

        policies = PolicyService(self.db)
        wf = await policies.workflow(current.org_id, project.id)
        sec = await policies.security(current.org_id, project.id)
        if body.options.execution_profile_id:
            prof = await self.db.get(ExecutionProfile, body.options.execution_profile_id)
            if prof is None or prof.organization_id != current.org_id or not prof.enabled:
                raise ValidationError("Selected execution profile is not available.")
        settings = resolve_task_settings(wf, sec, body.options, task_type=body.task_type.value,
                                         permissions=current.permissions)

        task = EngineeringTask(
            organization_id=current.org_id, project_id=project.id, user_id=current.id,
            issue_iid=body.issue_iid, issue_title=issue_title, issue_web_url=issue_url,
            title=body.title.strip(), description=body.description, expected_outcome=body.expected_outcome,
            additional_instructions=body.additional_instructions, acceptance_criteria=body.acceptance_criteria,
            task_type=body.task_type.value, execution_mode=settings["execution_mode"], status=TaskStatus.DRAFT.value,
            base_branch=base_branch, settings=settings, stage_states={}, progress=0,
        )
        self.db.add(task)
        await self.db.flush()
        task.workflow_thread_id = f"engineering-task-{task.id}"
        await self.events.emit(task, "task.created", f"Task created by {current.user.username}",
                               actor_user_id=current.id, data={"settings": settings})
        await record_audit(self.db, action="task.created", org_id=current.org_id, user_id=current.id,
                           resource_type="engineering_task", resource_id=task.id, ip_address=ip,
                           metadata={"project": project.path_with_namespace, "issue_iid": body.issue_iid,
                                     "execution_mode": settings["execution_mode"]})
        if body.submit:
            await self.start(current, task, sec.max_concurrent_tasks_per_user)
        return task

    async def start(self, current: CurrentUser, task: EngineeringTask, per_user_limit: int | None = None) -> None:
        if task.status != TaskStatus.DRAFT.value:
            raise ConflictError("Only draft tasks can be started.")
        if per_user_limit is None:
            per_user_limit = (await PolicyService(self.db).security(
                current.org_id, task.project_id)).max_concurrent_tasks_per_user
        general = await general_settings(self.db, current.org_id)
        if general.get("maintenance_mode") and not current.has(P.SETTINGS_MANAGE):
            raise ConflictError("CodePilot is in maintenance mode; new tasks cannot be started right now.",
                                code="maintenance_mode")
        active_q = select(func.count()).select_from(EngineeringTask).where(
            EngineeringTask.id != task.id, EngineeringTask.status.in_([s.value for s in ACTIVE]))
        active = (await self.db.execute(active_q.where(EngineeringTask.user_id == task.user_id))).scalar_one()
        if active >= per_user_limit:
            raise ConflictError(f"You already have {active} active tasks (limit {per_user_limit}).",
                                code="concurrency_limit")
        org_limit = int(general.get("maximum_concurrent_tasks") or 0)
        if org_limit:
            org_active = (await self.db.execute(active_q.where(
                EngineeringTask.organization_id == current.org_id))).scalar_one()
            if org_active >= org_limit:
                raise ConflictError(f"The organization already runs {org_active} tasks (limit {org_limit}). "
                                    "Try again when one finishes.", code="concurrency_limit")
        await self.events.set_status(task, TaskStatus.QUEUED, message="Task queued for execution",
                                     actor_user_id=current.id)
        self._dispatch_after_commit(lambda: self.dispatcher.start(str(task.id)))

    def _dispatch_after_commit(self, fn) -> None:
        dispatch_after_commit(self.db, fn)

    # ------------------------------------------------------------------ commands
    async def update(self, current: CurrentUser, task: EngineeringTask, body: TaskUpdate) -> EngineeringTask:
        if task.user_id != current.id:
            raise AuthorizationError("Only the task creator can edit it.")
        if task.status != TaskStatus.DRAFT.value:
            raise ConflictError("Only draft tasks can be edited.")
        for k, v in body.model_dump(exclude_none=True).items():
            setattr(task, k, v)
        return task

    async def cancel(self, current: CurrentUser, task: EngineeringTask, ip: str | None = None) -> None:
        current.require(P.TASKS_CANCEL)
        if task.user_id != current.id and not current.has(P.TASKS_VIEW_ALL):
            raise AuthorizationError("Only the task creator or an administrator can cancel this task.")
        if task.status in (TaskStatus.COMPLETED.value, TaskStatus.CANCELLED.value):
            raise ConflictError("Task is already finished.")
        task.cancel_requested = True
        await self.events.emit(task, "task.cancel_requested", f"Cancellation requested by {current.user.username}",
                               level="warning", actor_user_id=current.id)
        if task.status not in {s.value for s in RUNNING}:
            # nothing is executing: cancel immediately (checkpoint is preserved for inspection)
            await self.expire_pending_approvals(task, "Task cancelled")
            await self.events.set_status(task, TaskStatus.CANCELLED, message="Task cancelled",
                                         actor_user_id=current.id)
        await record_audit(self.db, action="task.cancelled", org_id=task.organization_id, user_id=current.id,
                           resource_type="engineering_task", resource_id=task.id, ip_address=ip)

    async def expire_pending_approvals(self, task: EngineeringTask, reason: str) -> None:
        rows = (await self.db.execute(select(TaskApproval).where(
            TaskApproval.task_id == task.id, TaskApproval.status == "pending"))).scalars()
        for a in rows:
            a.status = "expired"
            a.comments = reason
            a.resolved_at = datetime.now(UTC)

    async def retry(self, current: CurrentUser, task: EngineeringTask, ip: str | None = None) -> None:
        if task.user_id != current.id and not current.has(P.TASKS_VIEW_ALL):
            raise AuthorizationError("Only the task creator or an administrator can retry this task.")
        if task.status != TaskStatus.FAILED.value:
            raise ConflictError("Only failed tasks can be retried.")
        task.error = None
        task.cancel_requested = False
        await self.events.set_status(task, TaskStatus.QUEUED, message="Retry requested: resuming from last checkpoint",
                                     actor_user_id=current.id)
        await record_audit(self.db, action="task.retried", org_id=task.organization_id, user_id=current.id,
                           resource_type="engineering_task", resource_id=task.id, ip_address=ip)
        self._dispatch_after_commit(lambda: self.dispatcher.resume(str(task.id), None))


def is_waiting(task: EngineeringTask) -> bool:
    return task.status in {s.value for s in WAITING}
