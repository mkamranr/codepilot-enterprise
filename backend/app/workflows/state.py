"""Shared, fully serializable workflow state (spec §8.1).

Never put clients, sessions, file handles or credentials in here — the state is checkpointed to
PostgreSQL after every node. Tokens are fetched by user id at the point of use.
"""

from typing import Any, TypedDict


class EngineeringTaskState(TypedDict, total=False):
    task_id: str
    user_id: str
    org_id: str
    project_id: str
    instance_id: str
    gitlab_project_id: int
    issue_id: int | None
    project_path: str
    default_branch: str

    repository_path: str
    base_branch: str
    base_commit_sha: str
    working_branch: str | None

    task_title: str
    task_description: str
    task_type: str
    settings: dict[str, Any]

    repository_context: dict
    issue: dict | None
    issue_analysis: dict
    architecture_analysis: dict
    implementation_plan: dict
    plan_version: int
    plan_feedback: str | None
    plan_approved: bool

    changed_files: list[str]
    code_changes: dict
    coding_iteration: int
    extra_iterations: int
    review_cycles: int
    feedback: str | None

    planned_commands: list[dict]
    pending_commands: list[dict]
    approved_commands: list[str]
    approved_high_risk: list[str]
    execution_profile: str | None

    test_status: str | None
    test_results: dict
    review_results: dict
    review_verdict: str | None

    commit_sha: str | None
    committed_revision: int
    merge_request: dict | None

    route: str
    outcome: str | None
    workflow_status: str
    approval_required: bool
    pending_approval: str | None
    execution_attempts: int
    errors: list
