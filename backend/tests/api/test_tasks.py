import asyncio
import json

import httpx
import pytest
from sqlalchemy import select

from app.core.exceptions import WorkflowError
from app.database.models import AuditLog, EngineeringTask, TaskApproval
from app.modules.engineering_tasks.lifecycle import validate_transition
from tests.conftest import GITLAB_API, load_fixture, login

TASK = {
    "gitlab_project_id": 42, "task_type": "bug_fix", "issue_iid": 7,
    "title": "Fix negative invoice totals", "description": "Cap discounts at 100%.",
    "acceptance_criteria": ["Discounts above 100% produce a total of 0"],
    "options": {"execution_mode": "supervised"},
}


async def create(client, **overrides):
    resp = await client.post("/api/v1/tasks", json={**TASK, **overrides})
    assert resp.status_code == 201, resp.text
    return resp.json()


async def test_create_task_queues_and_dispatches_after_commit(authed, app, session_factory):
    task = await create(authed)
    assert task["status"] == "queued"
    assert task["issue"] == {"iid": 7, "title": "Discount above 100% produces negative invoice totals",
                             "web_url": "https://gitlab.test/platform/billing-service/-/issues/7"}
    assert task["base_branch"] == "main"
    assert task["settings"]["require_plan_approval"] is True and task["settings"]["require_mr_approval"] is True
    assert [s["key"] for s in task["stages"]][0] == "repository_analysis"
    assert app.state.dispatcher.calls == [("start", task["id"], None)]
    async with session_factory() as db:
        row = await db.get(EngineeringTask, task["id"])
        assert row.workflow_thread_id == f"engineering-task-{task['id']}"
        assert (await db.execute(select(AuditLog).where(AuditLog.action == "task.created"))).scalar_one()


async def test_draft_task_is_not_dispatched(authed, app):
    task = await create(authed, submit=False)
    assert task["status"] == "draft" and app.state.dispatcher.calls == []
    started = (await authed.post(f"/api/v1/tasks/{task['id']}/start")).json()
    assert started["status"] == "queued" and app.state.dispatcher.calls[0][0] == "start"


async def test_reporter_cannot_create_tasks(authed, gitlab_mock):
    gitlab_mock.get(f"{GITLAB_API}/projects/42").mock(
        return_value=httpx.Response(200, json=load_fixture("project_42_reporter.json")))
    resp = await authed.post("/api/v1/tasks", json=TASK)
    assert resp.status_code == 403 and resp.json()["error"]["code"] == "gitlab_access_insufficient"


async def test_missing_base_branch_rejected(authed, gitlab_mock):
    gitlab_mock.get(f"{GITLAB_API}/projects/42/repository/branches/nope").mock(
        return_value=httpx.Response(404, json={"message": "404 Branch Not Found"}))
    resp = await authed.post("/api/v1/tasks", json={**TASK, "base_branch": "nope"})
    assert resp.status_code == 422 and resp.json()["error"]["code"] == "branch_not_found"


async def test_autonomous_mode_requires_permission(client, gitlab_mock, app):
    await login(client, gitlab_mock)  # first user = super admin
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as dev:
        await login(dev, gitlab_mock, "user_second.json")  # developer
        resp = await dev.post("/api/v1/tasks", json={**TASK, "options": {"execution_mode": "autonomous"}})
        assert resp.status_code == 403
        policy = (await dev.get("/api/v1/policies/effective", params={"gitlab_project_id": 42})).json()
        assert "autonomous" not in policy["available_execution_modes"]
    ok = await create(client, options={"execution_mode": "autonomous"})
    assert ok["settings"]["require_plan_approval"] is False
    assert ok["settings"]["require_mr_approval"] is True  # mandatory in default policy


async def test_mandatory_policy_cannot_be_relaxed(authed):
    task = await create(authed, options={"execution_mode": "supervised", "require_mr_approval": False,
                                         "require_plan_approval": False})
    assert task["settings"]["require_mr_approval"] is True
    assert task["settings"]["require_plan_approval"] is False


async def test_status_transitions_are_validated():
    validate_transition("queued", "initializing")
    validate_transition("failed", "queued")
    with pytest.raises(WorkflowError):
        validate_transition("completed", "coding")
    with pytest.raises(WorkflowError):
        validate_transition("draft", "coding")


async def test_cancel_queued_task(authed):
    task = await create(authed)
    resp = await authed.post(f"/api/v1/tasks/{task['id']}/cancel")
    assert resp.json()["status"] == "cancelled"
    assert (await authed.post(f"/api/v1/tasks/{task['id']}/cancel")).status_code == 409


async def test_other_user_without_gitlab_access_cannot_view_task(authed, gitlab_mock, app):
    task = await create(authed)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as other:
        await login(other, gitlab_mock, "user_second.json")
        gitlab_mock.get(f"{GITLAB_API}/projects/42").mock(
            return_value=httpx.Response(404, json={"message": "404 Project Not Found"}))
        assert (await other.get(f"/api/v1/tasks/{task['id']}")).status_code == 404
        assert (await other.get("/api/v1/tasks")).json()["items"] == []


async def _pending_approval(session_factory, task_id: str) -> str:
    from app.modules.approvals.service import ApprovalService, ApprovalType
    from app.modules.engineering_tasks.events import TaskEventService

    async with session_factory() as db:
        task = await db.get(EngineeringTask, task_id)
        ev = TaskEventService(db)
        await ev.set_status(task, "initializing")
        await ev.set_status(task, "analyzing")
        await ev.set_status(task, "planning")
        await ev.set_status(task, "awaiting_approval")
        a = await ApprovalService(db).get_or_create(task, ApprovalType.IMPLEMENTATION_PLAN, "plan:1",
                                                    title="Approve implementation plan", payload={"version": 1})
        await db.commit()
        return str(a.id)


async def test_plan_approval_records_decision_and_resumes_workflow(authed, app, session_factory):
    task = await create(authed)
    approval_id = await _pending_approval(session_factory, task["id"])
    listed = (await authed.get("/api/v1/approvals")).json()
    assert [a["id"] for a in listed] == [approval_id]
    assert (await authed.get(f"/api/v1/tasks/{task['id']}")).json()["pending_approval"]["id"] == approval_id

    edited = {"summary": "Edited", "steps": []}
    resp = await authed.post(f"/api/v1/approvals/{approval_id}/approve", json={"comment": "LGTM", "edited_plan": edited})
    assert resp.status_code == 200 and resp.json()["status"] == "approved"
    kind, tid, payload = app.state.dispatcher.calls[-1]
    assert kind == "resume" and tid == task["id"]
    assert payload["decision"] == "approved" and payload["edited_plan"] == edited
    again = await authed.post(f"/api/v1/approvals/{approval_id}/approve")
    assert again.status_code == 409 and again.json()["error"]["code"] == "approval_resolved"
    async with session_factory() as db:
        assert (await db.execute(select(AuditLog).where(AuditLog.action == "approval.approved"))).scalar_one()


async def test_request_changes_requires_comment(authed, session_factory):
    task = await create(authed)
    approval_id = await _pending_approval(session_factory, task["id"])
    resp = await authed.post(f"/api/v1/approvals/{approval_id}/request-changes", json={"comment": " "})
    assert resp.status_code == 409
    async with session_factory() as db:
        assert (await db.get(TaskApproval, approval_id)).status == "pending"


async def test_events_and_dashboard(authed):
    task = await create(authed)
    events = (await authed.get(f"/api/v1/tasks/{task['id']}/events")).json()
    assert [e["event"] for e in events] == ["task.created", "task.status_changed"]
    assert [e["sequence"] for e in events] == [1, 2]
    dash = (await authed.get("/api/v1/dashboard/summary")).json()
    assert dash["metrics"]["total_tasks"] == 1 and dash["metrics"]["active_tasks"] == 1
    assert dash["recent_tasks"][0]["id"] == task["id"]
    activity = (await authed.get("/api/v1/activity")).json()
    assert activity["total"] == 2


async def test_sse_stream_replays_after_last_event_id_and_wakes_on_publish(authed, app, session_factory):
    from app.api.v1.tasks import iter_task_events
    from app.modules.engineering_tasks.events import TaskEventService

    task = await create(authed)
    redis = app.state.redis
    disconnected = False

    async def is_disconnected():
        return disconnected

    gen = iter_task_events(session_factory, redis, task["id"], 1, is_disconnected, poll_seconds=5)
    first = await gen.__anext__()
    assert first["id"] == "2" and json.loads(first["data"])["event"] == "task.status_changed"

    async def emit_later():
        await asyncio.sleep(0.2)
        async with session_factory() as db:
            t = await db.get(EngineeringTask, task["id"])
            await TaskEventService(db).emit(t, "agent.started", "Repository analysis started")
            await db.commit()  # after-commit hook publishes the wake-up on Redis

    asyncio.create_task(emit_later())
    start = asyncio.get_running_loop().time()
    nxt = await gen.__anext__()
    assert json.loads(nxt["data"])["event"] == "agent.started" and nxt["id"] == "3"
    assert asyncio.get_running_loop().time() - start < 4  # woken by pub/sub, not the 5s poll
    disconnected = True
    await gen.aclose()
