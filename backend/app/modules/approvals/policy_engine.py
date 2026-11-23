"""Workflow & security policies and their resolution into effective task settings.

Policies are enforced on the backend (spec §13.9): the UI only *displays* what this module decides.
"""

import fnmatch
import uuid
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AuthorizationError, ValidationError
from app.core.permissions import P
from app.database.models import Policy


class TaskType(StrEnum):
    BUG_FIX = "bug_fix"
    FEATURE = "feature"
    REFACTORING = "refactoring"
    PERFORMANCE = "performance"
    SECURITY = "security"
    TEST_GENERATION = "test_generation"
    DOCUMENTATION = "documentation"
    CUSTOM = "custom"


class ExecutionMode(StrEnum):
    ASSISTED = "assisted"
    SUPERVISED = "supervised"
    AUTONOMOUS = "autonomous"


Severity = Literal["critical", "high", "medium", "low", "info"]
SEVERITY_RANK = {"critical": 4, "high": 3, "medium": 2, "low": 1, "info": 0}


class WorkflowPolicy(BaseModel):
    default_execution_mode: ExecutionMode = ExecutionMode.SUPERVISED
    allowed_execution_modes: list[ExecutionMode] = Field(default_factory=lambda: list(ExecutionMode))
    require_plan_approval: bool = True
    require_code_modification_approval: bool = False
    require_code_review: bool = True
    require_mr_approval: bool = True
    # Settings listed here cannot be relaxed by users when creating a task.
    mandatory: list[str] = Field(default_factory=lambda: ["require_mr_approval"])
    max_coding_iterations: int = Field(3, ge=1, le=20)
    max_review_cycles: int = Field(2, ge=0, le=10)
    max_agent_retries: int = Field(2, ge=0, le=10)
    max_workflow_duration_minutes: int = Field(180, ge=5)
    max_token_budget: int = Field(2_000_000, ge=1000)
    automatic_test_execution: bool = True
    automatic_code_review: bool = True
    automatic_mr_creation: bool = False
    allowed_task_types: list[TaskType] = Field(default_factory=lambda: list(TaskType))
    branch_prefix: str = "ai-agent/"
    mr_labels: list[str] = Field(default_factory=lambda: ["ai-generated"])
    mr_close_issue: bool = False
    comment_on_issue: bool = True
    review_blocking_severity: Severity = "high"
    allow_self_approval: bool = True


class SecurityPolicy(BaseModel):
    allowed_project_ids: list[int] = Field(default_factory=list)  # empty = all projects the user can access
    allowed_group_paths: list[str] = Field(default_factory=list)
    protected_branch_patterns: list[str] = Field(
        default_factory=lambda: ["main", "master", "develop", "release/*", "production", "prod"]
    )
    secret_scanning_enabled: bool = True
    sensitive_file_patterns: list[str] = Field(default_factory=lambda: [
        ".env", ".env.*", "*.env", "*.pem", "*.key", "*.p12", "*.pfx", "*.jks", "id_rsa*", "id_ed25519*",
        "*credentials*", "*secrets*.y*ml", ".npmrc", ".pypirc", ".netrc", "*.kdbx",
    ])
    max_file_size_kb: int = 512
    max_repository_size_mb: int = 500
    network_access_policy: Literal["deny", "approval", "allow"] = "deny"
    require_approval_dependency_changes: bool = True
    dependency_file_patterns: list[str] = Field(default_factory=lambda: [
        "requirements*.txt", "pyproject.toml", "Pipfile*", "poetry.lock", "uv.lock", "package.json",
        "package-lock.json", "yarn.lock", "pnpm-lock.yaml", "*.csproj", "packages.config", "pom.xml",
        "build.gradle*", "go.mod", "go.sum", "Cargo.toml", "Gemfile*",
    ])
    require_approval_migrations: bool = True
    migration_patterns: list[str] = Field(default_factory=lambda: [
        "*/migrations/*", "*/alembic/versions/*", "*.sql", "*/Migrations/*", "*/db/migrate/*",
    ])
    require_approval_security_changes: bool = True
    security_path_patterns: list[str] = Field(default_factory=lambda: [
        "*auth*", "*security*", "*permission*", "*crypto*", "*password*", "*token*", "*session*",
    ])
    restrict_autonomous_execution: bool = True
    max_concurrent_tasks_per_user: int = 3

    def is_sensitive_file(self, path: str) -> bool:
        name = path.rsplit("/", 1)[-1]
        return any(fnmatch.fnmatch(name, p) or fnmatch.fnmatch(path, p) for p in self.sensitive_file_patterns)

    def is_protected_branch(self, branch: str) -> bool:
        return any(fnmatch.fnmatch(branch, p) for p in self.protected_branch_patterns)

    def high_risk_reasons(self, path: str) -> list[str]:
        reasons: list[str] = []
        name = path.rsplit("/", 1)[-1]
        lower = path.lower()

        def match(patterns: list[str]) -> bool:
            return any(fnmatch.fnmatch(name, p) or fnmatch.fnmatch(path, p) or fnmatch.fnmatch(lower, p.lower())
                       for p in patterns)

        if self.require_approval_dependency_changes and match(self.dependency_file_patterns):
            reasons.append("dependency_change")
        if self.require_approval_migrations and match(self.migration_patterns):
            reasons.append("database_migration")
        if self.require_approval_security_changes and match(self.security_path_patterns):
            reasons.append("security_sensitive")
        return reasons


POLICY_MODELS: dict[str, type[BaseModel]] = {"workflow": WorkflowPolicy, "security": SecurityPolicy}


class TaskExecutionOptions(BaseModel):
    """What a user may request when creating a task (subject to policy)."""

    execution_mode: ExecutionMode | None = None
    require_plan_approval: bool | None = None
    require_code_review: bool | None = None
    require_mr_approval: bool | None = None
    max_coding_iterations: int | None = Field(None, ge=1, le=20)
    execution_profile_id: uuid.UUID | None = None


class PolicyService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def _row(self, org_id: uuid.UUID, kind: str, project_id: uuid.UUID | None) -> Policy | None:
        q = select(Policy).where(Policy.organization_id == org_id, Policy.kind == kind)
        q = q.where(Policy.project_id == project_id) if project_id else q.where(Policy.project_id.is_(None))
        return (await self.db.execute(q.order_by(Policy.version.desc()).limit(1))).scalar_one_or_none()

    async def get_raw(self, org_id: uuid.UUID, kind: str, project_id: uuid.UUID | None = None) -> dict[str, Any]:
        row = await self._row(org_id, kind, project_id)
        return dict(row.settings) if row else {}

    async def effective(self, org_id: uuid.UUID, kind: str, project_id: uuid.UUID | None = None):
        model = POLICY_MODELS[kind]
        merged = await self.get_raw(org_id, kind, None)
        if project_id:
            merged.update(await self.get_raw(org_id, kind, project_id))
        return model.model_validate(merged)

    async def workflow(self, org_id: uuid.UUID, project_id: uuid.UUID | None = None) -> WorkflowPolicy:
        return await self.effective(org_id, "workflow", project_id)

    async def security(self, org_id: uuid.UUID, project_id: uuid.UUID | None = None) -> SecurityPolicy:
        return await self.effective(org_id, "security", project_id)

    async def save(self, org_id: uuid.UUID, kind: str, settings: dict[str, Any], *, project_id: uuid.UUID | None,
                   user_id: uuid.UUID | None) -> Policy:
        model = POLICY_MODELS[kind]
        if project_id is None:
            validated = model.model_validate(settings).model_dump(mode="json")
        else:  # project overrides are partial; validate by merging over global
            base = await self.get_raw(org_id, kind, None)
            model.model_validate({**base, **settings})
            validated = settings
        row = await self._row(org_id, kind, project_id)
        if row is None:
            row = Policy(organization_id=org_id, kind=kind, project_id=project_id, settings=validated,
                         updated_by=user_id, version=1)
            self.db.add(row)
        else:
            row.settings = validated
            row.version += 1
            row.updated_by = user_id
        await self.db.flush()
        return row


def resolve_task_settings(
    wf: WorkflowPolicy,
    sec: SecurityPolicy,
    opts: TaskExecutionOptions,
    *,
    task_type: str,
    permissions: frozenset[str],
) -> dict[str, Any]:
    """Combine policy + user choices. Users can make things stricter, never looser than mandatory policy."""
    if task_type not in [t.value for t in wf.allowed_task_types]:
        raise ValidationError(f"Task type '{task_type}' is not allowed by workflow policy.")
    mode = opts.execution_mode or wf.default_execution_mode
    if mode not in wf.allowed_execution_modes:
        raise ValidationError(f"Execution mode '{mode}' is not allowed by workflow policy.")
    if mode == ExecutionMode.AUTONOMOUS and sec.restrict_autonomous_execution and \
            P.TASKS_EXECUTE_AUTONOMOUS.value not in permissions:
        raise AuthorizationError("Autonomous execution requires the tasks.execute_autonomous permission.")

    def approval(name: str) -> bool:
        """Mandatory -> on. Assisted -> on. Autonomous -> off (routine). Supervised -> user choice or policy."""
        policy_value: bool = getattr(wf, name)
        if name in wf.mandatory and policy_value:
            return True
        if mode == ExecutionMode.ASSISTED:
            return True
        if mode == ExecutionMode.AUTONOMOUS:
            if name == "require_mr_approval":
                return not wf.automatic_mr_creation
            return False
        chosen = getattr(opts, name, None)
        return policy_value if chosen is None else bool(chosen)

    max_iter = min(opts.max_coding_iterations or wf.max_coding_iterations, wf.max_coding_iterations)
    if "require_code_review" in wf.mandatory and wf.require_code_review:
        require_review = True
    else:
        require_review = wf.require_code_review if opts.require_code_review is None else bool(opts.require_code_review)
    return {
        "execution_mode": mode.value,
        "require_plan_approval": approval("require_plan_approval"),
        "require_code_modification_approval": approval("require_code_modification_approval"),
        "require_code_review": require_review and wf.automatic_code_review,
        "require_mr_approval": approval("require_mr_approval"),
        "automatic_test_execution": wf.automatic_test_execution,
        "max_coding_iterations": max_iter,
        "max_review_cycles": wf.max_review_cycles,
        "max_agent_retries": wf.max_agent_retries,
        "max_token_budget": wf.max_token_budget,
        "max_workflow_duration_minutes": wf.max_workflow_duration_minutes,
        "execution_profile_id": str(opts.execution_profile_id) if opts.execution_profile_id else None,
        "branch_prefix": wf.branch_prefix,
        "mr_labels": wf.mr_labels,
        "mr_close_issue": wf.mr_close_issue,
        "comment_on_issue": wf.comment_on_issue,
        "review_blocking_severity": wf.review_blocking_severity,
    }


def describe_policy_for_ui(wf: WorkflowPolicy, sec: SecurityPolicy, permissions: frozenset[str]) -> dict[str, Any]:
    modes = [m.value for m in wf.allowed_execution_modes]
    if sec.restrict_autonomous_execution and P.TASKS_EXECUTE_AUTONOMOUS.value not in permissions:
        modes = [m for m in modes if m != ExecutionMode.AUTONOMOUS.value]
    return {
        "workflow": wf.model_dump(mode="json"),
        "available_execution_modes": modes,
        "locked": [m for m in wf.mandatory if getattr(wf, m, False)],
        "security": {
            "protected_branch_patterns": sec.protected_branch_patterns,
            "network_access_policy": sec.network_access_policy,
            "require_approval_dependency_changes": sec.require_approval_dependency_changes,
            "require_approval_migrations": sec.require_approval_migrations,
            "require_approval_security_changes": sec.require_approval_security_changes,
        },
    }
