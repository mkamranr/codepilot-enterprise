"""Pins the response keys that frontend/src/lib/types.ts relies on. Update both together."""

from tests.api.test_tasks import _pending_approval, create

TASK_KEYS = {
    "id", "title", "description", "task_type", "execution_mode", "status", "progress", "current_stage",
    "current_agent", "project", "issue", "base_branch", "working_branch", "expected_outcome",
    "additional_instructions", "acceptance_criteria", "settings", "summary", "error", "stages", "tokens",
    "coding_iterations", "cancel_requested", "created_by", "user_id", "created_at", "updated_at", "queued_at",
    "execution_started_at", "execution_completed_at", "last_event_sequence", "pending_approval", "merge_request",
}
TASK_ROW_KEYS = {"id", "title", "task_type", "status", "progress", "execution_mode", "current_agent", "current_stage",
                 "project", "issue_iid", "created_by", "created_at", "updated_at"}
APPROVAL_KEYS = {"id", "task_id", "approval_type", "status", "title", "priority", "payload", "comments", "decision",
                 "requested_at", "resolved_at", "requested_by"}
PROJECT_KEYS = {"gitlab_project_id", "id", "name", "path_with_namespace", "namespace", "description", "visibility",
                "default_branch", "last_activity_at", "web_url", "avatar_url", "access_level", "access_level_name",
                "favorite", "pinned"}
EVENT_KEYS = {"id", "sequence", "task_id", "event", "level", "agent", "stage", "message", "data", "timestamp"}
PAGE_KEYS = {"items", "total", "page", "per_page", "next_page"}


async def test_response_shapes_match_frontend_types(authed, session_factory):
    task = await create(authed)
    await _pending_approval(session_factory, task["id"])

    detail = (await authed.get(f"/api/v1/tasks/{task['id']}")).json()
    assert set(detail) == TASK_KEYS
    assert set(detail["pending_approval"]) == APPROVAL_KEYS
    assert {"key", "label", "status"} <= set(detail["stages"][0])
    assert set(detail["tokens"]) == {"input", "output", "budget"}
    assert {"id", "gitlab_project_id", "name", "path_with_namespace", "web_url"} <= set(detail["project"])

    rows = (await authed.get("/api/v1/tasks")).json()
    assert set(rows) == PAGE_KEYS and set(rows["items"][0]) == TASK_ROW_KEYS

    approvals = (await authed.get("/api/v1/approvals")).json()
    assert isinstance(approvals, list) and set(approvals[0]) == APPROVAL_KEYS | {"task"}
    assert set(approvals[0]["task"]) == {"id", "title", "status", "project", "issue_iid"}

    projects = (await authed.get("/api/v1/gitlab/projects")).json()
    assert PROJECT_KEYS <= set(projects["items"][0])

    events = (await authed.get(f"/api/v1/tasks/{task['id']}/events")).json()
    assert set(events[0]) == EVENT_KEYS

    me = (await authed.get("/api/v1/auth/me")).json()
    assert {"id", "username", "permissions", "role", "role_display_name", "gitlab_accounts"} <= set(me)

    policy = (await authed.get("/api/v1/policies/effective", params={"gitlab_project_id": 42})).json()
    assert {"workflow", "available_execution_modes", "locked", "security"} <= set(policy)
    assert {"mandatory", "max_coding_iterations", "allowed_execution_modes"} <= set(policy["workflow"])
