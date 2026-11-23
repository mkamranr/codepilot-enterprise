"""Human-in-the-loop approvals (spec §8.3, §12.7)."""

import uuid
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ApprovalError, AuthorizationError, NotFoundError
from app.core.permissions import GITLAB_DEVELOPER, P
from app.database.models import EngineeringTask, TaskApproval, User
from app.modules.approvals.policy_engine import PolicyService
from app.modules.audit.service import record_audit
from app.modules.engineering_tasks.events import TaskEventService
from app.modules.notifications.service import notify


class ApprovalType(StrEnum):
    IMPLEMENTATION_PLAN = "implementation_plan"
    CODE_MODIFICATION = "code_modification"
    SENSITIVE_COMMAND = "sensitive_command"
    HIGH_RISK_CHANGE = "high_risk_change"
    MERGE_REQUEST = "merge_request"
    INTERVENTION = "intervention"


class Decision(StrEnum):
    APPROVE = "approved"
    REJECT = "rejected"
    REQUEST_CHANGES = "changes_requested"


REQUIRED_PERMISSION = {
    ApprovalType.IMPLEMENTATION_PLAN: P.TASKS_APPROVE_PLAN,
    ApprovalType.CODE_MODIFICATION: P.TASKS_APPROVE_CHANGES,
    ApprovalType.SENSITIVE_COMMAND: P.TASKS_APPROVE_CHANGES,
    ApprovalType.HIGH_RISK_CHANGE: P.TASKS_APPROVE_CHANGES,
    ApprovalType.INTERVENTION: P.TASKS_APPROVE_CHANGES,
    ApprovalType.MERGE_REQUEST: P.TASKS_APPROVE_MR,
}
ALLOWED_DECISIONS = {
    ApprovalType.IMPLEMENTATION_PLAN: {Decision.APPROVE, Decision.REJECT, Decision.REQUEST_CHANGES},
    ApprovalType.MERGE_REQUEST: {Decision.APPROVE, Decision.REJECT, Decision.REQUEST_CHANGES},
    ApprovalType.HIGH_RISK_CHANGE: {Decision.APPROVE, Decision.REJECT, Decision.REQUEST_CHANGES},
    ApprovalType.CODE_MODIFICATION: {Decision.APPROVE, Decision.REJECT},
    ApprovalType.SENSITIVE_COMMAND: {Decision.APPROVE, Decision.REJECT},
    ApprovalType.INTERVENTION: {Decision.APPROVE, Decision.REJECT, Decision.REQUEST_CHANGES},
}


class ApprovalService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.events = TaskEventService(db)

    async def get_or_create(self, task: EngineeringTask, approval_type: ApprovalType, request_key: str, *,
                            title: str, payload: dict[str, Any], priority: str = "normal") -> TaskApproval:
        existing = (await self.db.execute(select(TaskApproval).where(
            TaskApproval.task_id == task.id, TaskApproval.request_key == request_key))).scalar_one_or_none()
        if existing is not None:
            return existing
        approval = TaskApproval(organization_id=task.organization_id, task_id=task.id,
                                approval_type=approval_type.value, request_key=request_key,
                                requested_by=task.user_id, title=title, payload=payload, priority=priority)
        self.db.add(approval)
        await self.db.flush()
        await self.events.emit(task, "approval.required", title, level="warning",
                               data={"approval_id": str(approval.id), "approval_type": approval_type.value})
        await notify(self.db, task.organization_id, task.user_id, "approval.required", title,
                     link=f"/tasks/{task.id}?approval={approval.id}")
        return approval

    async def decide(self, *, approval_id: uuid.UUID, user: User, permissions: frozenset[str],
                     decision: Decision, comment: str | None, edited_plan: dict | None, gitlab_service,
                     ip: str | None = None) -> TaskApproval:
        approval = (await self.db.execute(select(TaskApproval).where(TaskApproval.id == approval_id)
                                          .with_for_update(of=TaskApproval))).scalar_one_or_none()
        if approval is None or approval.organization_id != user.organization_id:
            raise NotFoundError("Approval not found.")
        atype = ApprovalType(approval.approval_type)
        if approval.status != "pending":
            raise ApprovalError(f"This approval was already {approval.status}.", code="approval_resolved")
        if REQUIRED_PERMISSION[atype].value not in permissions:
            raise AuthorizationError(f"Missing permission {REQUIRED_PERMISSION[atype].value}.")
        if decision not in ALLOWED_DECISIONS[atype]:
            raise ApprovalError(f"Decision '{decision.value}' is not valid for {atype.value}.")
        task = approval.task
        wf = await PolicyService(self.db).workflow(task.organization_id, task.project_id)
        if not wf.allow_self_approval and task.user_id == user.id and decision == Decision.APPROVE:
            raise AuthorizationError("Workflow policy requires approval by a different user.",
                                     code="self_approval_forbidden")
        # Approving work that will write to GitLab requires write access to the project in GitLab.
        await gitlab_service.ensure_access(user, task.project, GITLAB_DEVELOPER)
        if edited_plan is not None and atype != ApprovalType.IMPLEMENTATION_PLAN:
            raise ApprovalError("Only implementation plans can be edited.")
        if decision == Decision.REQUEST_CHANGES and not (comment or "").strip():
            raise ApprovalError("Please describe the requested changes.")

        approval.status = decision.value
        approval.approved_by = user.id
        approval.comments = comment
        approval.resolved_at = datetime.now(UTC)
        approval.decision_payload = {"decision": decision.value, "comment": comment, "edited_plan": edited_plan,
                                     "decided_by": user.username}
        await self.events.emit(task, "approval.resolved",
                               f"{atype.value.replace('_', ' ').title()} {decision.value.replace('_', ' ')} by "
                               f"{user.username}", actor_user_id=user.id,
                               data={"approval_id": str(approval.id), "decision": decision.value,
                                     "comment": comment, "plan_edited": edited_plan is not None})
        await record_audit(self.db, action=f"approval.{decision.value}", org_id=user.organization_id,
                           user_id=user.id, resource_type="task_approval", resource_id=approval.id, ip_address=ip,
                           metadata={"task_id": str(task.id), "approval_type": atype.value, "comment": comment})
        return approval
