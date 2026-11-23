"""Task status state machine and workflow stage definitions (spec §6.2)."""

from enum import StrEnum

from app.core.exceptions import WorkflowError


class TaskStatus(StrEnum):
    DRAFT = "draft"
    QUEUED = "queued"
    INITIALIZING = "initializing"
    ANALYZING = "analyzing"
    PLANNING = "planning"
    AWAITING_APPROVAL = "awaiting_approval"
    CODING = "coding"
    TESTING = "testing"
    REVIEWING = "reviewing"
    FIXING = "fixing"
    AWAITING_MR_APPROVAL = "awaiting_mr_approval"
    CREATING_MR = "creating_mr"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


S = TaskStatus
TERMINAL = {S.COMPLETED, S.CANCELLED}
WAITING = {S.AWAITING_APPROVAL, S.AWAITING_MR_APPROVAL}
RUNNING = {S.INITIALIZING, S.ANALYZING, S.PLANNING, S.CODING, S.TESTING, S.REVIEWING, S.FIXING, S.CREATING_MR}
ACTIVE = RUNNING | WAITING | {S.QUEUED}

_WORK = {S.CODING, S.TESTING, S.REVIEWING, S.FIXING, S.AWAITING_APPROVAL, S.AWAITING_MR_APPROVAL, S.CREATING_MR}
TRANSITIONS: dict[TaskStatus, set[TaskStatus]] = {
    S.DRAFT: {S.QUEUED, S.CANCELLED},
    S.QUEUED: {S.INITIALIZING, S.ANALYZING, S.PLANNING, S.CANCELLED, S.FAILED} | _WORK,  # resume after restart
    S.INITIALIZING: {S.ANALYZING, S.FAILED, S.CANCELLED},
    S.ANALYZING: {S.PLANNING, S.FAILED, S.CANCELLED},
    S.PLANNING: {S.AWAITING_APPROVAL, S.CODING, S.FAILED, S.CANCELLED},
    S.AWAITING_APPROVAL: {S.PLANNING, S.CODING, S.FIXING, S.TESTING, S.REVIEWING, S.AWAITING_MR_APPROVAL,
                          S.CREATING_MR, S.FAILED, S.CANCELLED},
    S.CODING: {S.TESTING, S.REVIEWING, S.AWAITING_APPROVAL, S.AWAITING_MR_APPROVAL, S.CREATING_MR, S.FAILED,
               S.CANCELLED},
    S.TESTING: {S.FIXING, S.REVIEWING, S.AWAITING_APPROVAL, S.AWAITING_MR_APPROVAL, S.CREATING_MR, S.FAILED,
                S.CANCELLED},
    S.FIXING: {S.TESTING, S.REVIEWING, S.AWAITING_APPROVAL, S.AWAITING_MR_APPROVAL, S.CREATING_MR, S.FAILED,
               S.CANCELLED},
    S.REVIEWING: {S.FIXING, S.AWAITING_APPROVAL, S.AWAITING_MR_APPROVAL, S.CREATING_MR, S.FAILED, S.CANCELLED},
    S.AWAITING_MR_APPROVAL: {S.CREATING_MR, S.FIXING, S.FAILED, S.CANCELLED},
    S.CREATING_MR: {S.COMPLETED, S.FAILED},
    S.FAILED: {S.QUEUED, S.CANCELLED},
    S.COMPLETED: set(),
    S.CANCELLED: set(),
}


def validate_transition(current: str, new: str) -> None:
    cur, nxt = TaskStatus(current), TaskStatus(new)
    if cur == nxt and cur not in TERMINAL:
        return
    if nxt not in TRANSITIONS[cur]:
        raise WorkflowError(f"Invalid task status transition {cur.value} -> {nxt.value}.", code="invalid_transition")


class Stage(StrEnum):
    REPOSITORY_ANALYSIS = "repository_analysis"
    ISSUE_INVESTIGATION = "issue_investigation"
    ARCHITECTURE = "architecture"
    PLANNING = "planning"
    PLAN_APPROVAL = "plan_approval"
    BRANCH = "branch"
    CODING = "coding"
    TESTING = "testing"
    REVIEW = "review"
    MR_APPROVAL = "mr_approval"
    MERGE_REQUEST = "merge_request"


STAGE_ORDER = list(Stage)
STAGE_LABELS = {
    Stage.REPOSITORY_ANALYSIS: "Repository Analysis",
    Stage.ISSUE_INVESTIGATION: "Issue Investigation",
    Stage.ARCHITECTURE: "Architecture Analysis",
    Stage.PLANNING: "Implementation Plan",
    Stage.PLAN_APPROVAL: "Plan Approval",
    Stage.BRANCH: "Working Branch",
    Stage.CODING: "Coding",
    Stage.TESTING: "Testing",
    Stage.REVIEW: "Code Review",
    Stage.MR_APPROVAL: "MR Approval",
    Stage.MERGE_REQUEST: "Merge Request",
}


def progress_for(stage: str, status: str) -> int:
    idx = STAGE_ORDER.index(Stage(stage))
    base = int(idx / len(STAGE_ORDER) * 100)
    if status in ("completed", "skipped"):
        base = int((idx + 1) / len(STAGE_ORDER) * 100)
    return min(base, 99)
