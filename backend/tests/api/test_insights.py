"""Dashboard trends, agent roster/detail and workspace projects (aggregates behind the redesigned screens)."""

from datetime import UTC, datetime, timedelta

import httpx

from app.database.models import AgentExecution, EngineeringTask
from tests.api.test_tasks import create
from tests.conftest import GITLAB_API, load_fixture


async def _seed(session_factory, task_id):
    now = datetime.now(UTC)
    async with session_factory() as db:
        task = await db.get(EngineeringTask, task_id)
        org = task.organization_id
        # one finished task yesterday that took 30 minutes ...
        task.status = "completed"
        task.execution_started_at = now - timedelta(days=1, minutes=30)
        task.execution_completed_at = now - timedelta(days=1)
        # ... a planning run that succeeded, one that failed, and a coding run in progress on another task
        db.add_all([
            AgentExecution(organization_id=org, task_id=task.id, agent_name="planning_agent", stage="planning",
                           status="completed", duration_ms=4000, tokens_input=100, tokens_output=50,
                           started_at=now - timedelta(days=1, minutes=20), completed_at=now - timedelta(days=1)),
            AgentExecution(organization_id=org, task_id=task.id, agent_name="planning_agent", stage="planning",
                           status="failed", duration_ms=1000, started_at=now - timedelta(days=1, minutes=25)),
        ])
        await db.commit()
        return org


async def test_dashboard_period_metrics_and_series(authed, session_factory):
    task = await create(authed)
    await _seed(session_factory, task["id"])
    body = (await authed.get("/api/v1/dashboard/summary", params={"period": "7d"})).json()
    assert body["period"] == "7d"
    m = body["period_metrics"]
    assert m["tasks_completed"] == 1 and m["tasks_created"] == 1
    assert m["avg_completion_seconds"] == 1800
    assert m["trends"]["tasks_completed"] is None  # nothing in the previous period to compare with
    assert len(body["series"]) == 7 and sum(d["completed"] for d in body["series"]) == 1
    assert set(body["agent_status"]) == {"healthy", "busy", "offline"}
    assert (await authed.get("/api/v1/dashboard/summary", params={"period": "1y"})).status_code == 422


async def test_agents_roster_and_detail(authed, session_factory):
    done = await create(authed)
    org = await _seed(session_factory, done["id"])
    running = await create(authed, title="Add pagination")
    async with session_factory() as db:
        t = await db.get(EngineeringTask, running["id"])
        t.status, t.progress = "coding", 55
        db.add(AgentExecution(organization_id=org, task_id=t.id, agent_name="coding_agent", stage="coding",
                              status="running"))
        await db.commit()

    agents = {a["name"]: a for a in (await authed.get("/api/v1/agents")).json()}
    planning, coding = agents["planning_agent"], agents["coding_agent"]
    assert planning["status"] == "healthy"
    assert planning["stats"]["completed"] == 1 and planning["stats"]["failed"] == 1
    assert planning["stats"]["success_rate"] == 50.0 and planning["stats"]["tasks_completed"] == 1
    assert len(planning["stats"]["daily"]) == 14 and sum(planning["stats"]["daily"]) == 1
    assert coding["status"] == "busy"
    assert coding["current_tasks"][0]["title"] == "Add pagination" and coding["current_tasks"][0]["progress"] == 55

    detail = (await authed.get("/api/v1/agents/planning_agent")).json()
    assert detail["configuration"]["active_prompt_version"] == 1
    assert [e["status"] for e in detail["recent_executions"]] == ["completed", "failed"]
    assert (await authed.get("/api/v1/agents/nope")).status_code == 404

    summary = (await authed.get("/api/v1/dashboard/summary")).json()
    assert summary["agent_status"]["busy"] == 1


async def test_workspace_projects_and_project_stats(authed, session_factory, gitlab_mock):
    gitlab_mock.get(f"{GITLAB_API}/projects/43").mock(return_value=httpx.Response(200, json=load_fixture("project_43.json")))
    task = await create(authed)
    await _seed(session_factory, task["id"])
    ws = (await authed.get("/api/v1/gitlab/projects/workspace")).json()
    assert ws["counts"]["all"] == 1 and ws["counts"]["idle"] == 1
    item = ws["items"][0]
    assert item["gitlab_project_id"] == 42 and item["status"] == "idle"
    assert item["tasks"]["completed"] == 1 and item["tasks"]["success_rate"] == 100

    listed = (await authed.get("/api/v1/gitlab/projects")).json()["items"]
    p42 = next(p for p in listed if p["gitlab_project_id"] == 42)
    assert p42["tasks"]["total"] == 1 and p42["status"] == "idle"
    assert next(p for p in listed if p["gitlab_project_id"] == 43)["status"] == "not_started"

    detail = (await authed.get("/api/v1/gitlab/projects/42")).json()
    assert detail["tasks"]["completed"] == 1

    # pinning a project with no tasks adds it to the workspace
    assert (await authed.post("/api/v1/gitlab/projects/43/preferences", json={"pinned": True})).status_code == 200
    ws = (await authed.get("/api/v1/gitlab/projects/workspace")).json()
    assert {i["gitlab_project_id"] for i in ws["items"]} == {42, 43} and ws["counts"]["not_started"] == 1


async def test_me_includes_organization_name(authed):
    assert (await authed.get("/api/v1/auth/me")).json()["organization_name"]
