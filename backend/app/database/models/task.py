"""Engineering tasks and everything they produce."""

import uuid
from datetime import datetime

from sqlalchemy import BigInteger, Boolean, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, Timestamps, UUIDPk, utcnow
from app.database.models.gitlab import Project


class EngineeringTask(UUIDPk, Timestamps, Base):
    __tablename__ = "engineering_tasks"
    organization_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id"), index=True)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), index=True)

    issue_iid: Mapped[int | None] = mapped_column(Integer)
    issue_title: Mapped[str | None] = mapped_column(Text)
    issue_web_url: Mapped[str | None] = mapped_column(Text)

    title: Mapped[str] = mapped_column(String(500))
    description: Mapped[str] = mapped_column(Text, default="")
    expected_outcome: Mapped[str | None] = mapped_column(Text)
    additional_instructions: Mapped[str | None] = mapped_column(Text)
    acceptance_criteria: Mapped[list[str]] = mapped_column(JSONB, default=list)
    task_type: Mapped[str] = mapped_column(String(50))
    execution_mode: Mapped[str] = mapped_column(String(50))
    status: Mapped[str] = mapped_column(String(50), index=True)
    base_branch: Mapped[str] = mapped_column(String(255))
    working_branch: Mapped[str | None] = mapped_column(String(255))
    workflow_thread_id: Mapped[str | None] = mapped_column(String(255))

    current_agent: Mapped[str | None] = mapped_column(String(100))
    current_stage: Mapped[str | None] = mapped_column(String(100))
    progress: Mapped[int] = mapped_column(Integer, default=0)
    # {stage: {status, started_at, completed_at, iteration, detail}}
    stage_states: Mapped[dict] = mapped_column(JSONB, default=dict)
    # Effective execution settings resolved from policy + user choices at submit time.
    settings: Mapped[dict] = mapped_column(JSONB, default=dict)

    tokens_input_total: Mapped[int] = mapped_column(BigInteger, default=0)
    tokens_output_total: Mapped[int] = mapped_column(BigInteger, default=0)
    coding_iterations: Mapped[int] = mapped_column(Integer, default=0)
    event_seq: Mapped[int] = mapped_column(BigInteger, default=0, server_default="0")

    cancel_requested: Mapped[bool] = mapped_column(Boolean, default=False)
    heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    error: Mapped[dict | None] = mapped_column(JSONB)
    summary: Mapped[str | None] = mapped_column(Text)

    queued_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    execution_started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    execution_completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    project: Mapped[Project] = relationship(lazy="joined", innerjoin=True)


class TaskEvent(UUIDPk, Base):
    __tablename__ = "task_events"
    __table_args__ = (UniqueConstraint("task_id", "sequence"),)
    organization_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    task_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("engineering_tasks.id", ondelete="CASCADE"), index=True)
    sequence: Mapped[int] = mapped_column(BigInteger)
    event_type: Mapped[str] = mapped_column(String(100))
    level: Mapped[str] = mapped_column(String(20), default="info")
    agent: Mapped[str | None] = mapped_column(String(100))
    stage: Mapped[str | None] = mapped_column(String(100))
    message: Mapped[str] = mapped_column(Text)
    data: Mapped[dict] = mapped_column(JSONB, default=dict)
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, server_default=func.now())


class AgentExecution(UUIDPk, Base):
    __tablename__ = "agent_executions"
    organization_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"))
    task_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("engineering_tasks.id", ondelete="CASCADE"), index=True)
    agent_name: Mapped[str] = mapped_column(String(100))
    stage: Mapped[str | None] = mapped_column(String(100))
    iteration: Mapped[int] = mapped_column(Integer, default=1)
    model_profile_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("model_profiles.id", ondelete="SET NULL"))
    model_identifier: Mapped[str | None] = mapped_column(String(255))
    prompt_version: Mapped[int | None] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(30))
    input_summary: Mapped[dict] = mapped_column(JSONB, default=dict)
    output_summary: Mapped[dict] = mapped_column(JSONB, default=dict)
    error: Mapped[str | None] = mapped_column(Text)
    tokens_input: Mapped[int] = mapped_column(BigInteger, default=0)
    tokens_output: Mapped[int] = mapped_column(BigInteger, default=0)
    duration_ms: Mapped[int] = mapped_column(BigInteger, default=0)
    retry_count: Mapped[int] = mapped_column(Integer, default=0)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class TaskArtifact(UUIDPk, Base):
    """Structured agent outputs (repository context, investigation, architecture, plan) for the UI."""

    __tablename__ = "task_artifacts"
    __table_args__ = (UniqueConstraint("task_id", "kind", "iteration"),)
    task_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("engineering_tasks.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(50))
    iteration: Mapped[int] = mapped_column(Integer, default=1)
    content: Mapped[dict] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class TaskApproval(UUIDPk, Base):
    __tablename__ = "task_approvals"
    organization_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    task_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("engineering_tasks.id", ondelete="CASCADE"), index=True)
    approval_type: Mapped[str] = mapped_column(String(50))
    # Stable key so a re-executed approval node finds its existing row (idempotency).
    request_key: Mapped[str] = mapped_column(String(200))
    requested_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    approved_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    status: Mapped[str] = mapped_column(String(30), default="pending", index=True)
    priority: Mapped[str] = mapped_column(String(20), default="normal")
    title: Mapped[str] = mapped_column(String(500))
    payload: Mapped[dict] = mapped_column(JSONB, default=dict)
    decision_payload: Mapped[dict | None] = mapped_column(JSONB)
    comments: Mapped[str | None] = mapped_column(Text)
    requested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    task: Mapped[EngineeringTask] = relationship(lazy="joined", innerjoin=True)


class CodeChange(UUIDPk, Base):
    __tablename__ = "code_changes"
    task_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("engineering_tasks.id", ondelete="CASCADE"), index=True)
    iteration: Mapped[int] = mapped_column(Integer, default=1)
    file_path: Mapped[str] = mapped_column(Text)
    change_type: Mapped[str] = mapped_column(String(20))  # added | modified | deleted
    old_content_hash: Mapped[str | None] = mapped_column(String(64))
    new_content_hash: Mapped[str | None] = mapped_column(String(64))
    original_content: Mapped[str | None] = mapped_column(Text)
    new_content: Mapped[str | None] = mapped_column(Text)
    diff_content: Mapped[str] = mapped_column(Text, default="")
    additions: Mapped[int] = mapped_column(Integer, default=0)
    deletions: Mapped[int] = mapped_column(Integer, default=0)
    explanation: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class TestRun(UUIDPk, Base):
    __tablename__ = "test_runs"
    __test__ = False  # not a pytest test class
    task_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("engineering_tasks.id", ondelete="CASCADE"), index=True)
    iteration: Mapped[int] = mapped_column(Integer, default=1)
    execution_profile: Mapped[str] = mapped_column(String(200))
    command: Mapped[str] = mapped_column(Text)
    kind: Mapped[str] = mapped_column(String(30), default="test")  # test | lint | typecheck | build
    status: Mapped[str] = mapped_column(String(30))  # passed | failed | error | timeout
    exit_code: Mapped[int | None] = mapped_column(Integer)
    total_tests: Mapped[int] = mapped_column(Integer, default=0)
    passed: Mapped[int] = mapped_column(Integer, default=0)
    failed: Mapped[int] = mapped_column(Integer, default=0)
    skipped: Mapped[int] = mapped_column(Integer, default=0)
    duration_ms: Mapped[int] = mapped_column(BigInteger, default=0)
    output: Mapped[str] = mapped_column(Text, default="")
    output_location: Mapped[str | None] = mapped_column(Text)
    cases: Mapped[list] = mapped_column(JSONB, default=list)
    analysis: Mapped[dict | None] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class CodeReview(UUIDPk, Base):
    __tablename__ = "code_reviews"
    task_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("engineering_tasks.id", ondelete="CASCADE"), index=True)
    iteration: Mapped[int] = mapped_column(Integer, default=1)
    status: Mapped[str] = mapped_column(String(30))  # passed | changes_required
    summary: Mapped[str] = mapped_column(Text, default="")
    findings_count: Mapped[int] = mapped_column(Integer, default=0)
    critical_count: Mapped[int] = mapped_column(Integer, default=0)
    high_count: Mapped[int] = mapped_column(Integer, default=0)
    medium_count: Mapped[int] = mapped_column(Integer, default=0)
    low_count: Mapped[int] = mapped_column(Integer, default=0)
    info_count: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    findings: Mapped[list["ReviewFinding"]] = relationship(lazy="selectin", cascade="all, delete-orphan")


class ReviewFinding(UUIDPk, Base):
    __tablename__ = "review_findings"
    review_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("code_reviews.id", ondelete="CASCADE"), index=True)
    severity: Mapped[str] = mapped_column(String(20))
    category: Mapped[str] = mapped_column(String(50))
    confirmed: Mapped[bool] = mapped_column(Boolean, default=False)
    file_path: Mapped[str | None] = mapped_column(Text)
    line_number: Mapped[int | None] = mapped_column(Integer)
    title: Mapped[str] = mapped_column(String(500))
    description: Mapped[str] = mapped_column(Text)
    evidence: Mapped[str | None] = mapped_column(Text)
    recommendation: Mapped[str | None] = mapped_column(Text)


class MergeRequest(UUIDPk, Base):
    __tablename__ = "merge_requests"
    organization_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"))
    task_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("engineering_tasks.id", ondelete="CASCADE"), unique=True)
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id"))
    gitlab_mr_iid: Mapped[int] = mapped_column(Integer)
    source_branch: Mapped[str] = mapped_column(String(255))
    target_branch: Mapped[str] = mapped_column(String(255))
    title: Mapped[str] = mapped_column(String(500))
    description: Mapped[str] = mapped_column(Text)
    labels: Mapped[list[str]] = mapped_column(JSONB, default=list)
    web_url: Mapped[str] = mapped_column(Text)
    state: Mapped[str] = mapped_column(String(30))
    commit_sha: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
