"""The workflow plans the dependency step only when package sources are enabled, and passes it to the sandbox."""

from sqlalchemy import select

from app.database.models import ExecutionProfile, TaskEvent
from app.workflows.runner import run_workflow
from tests.api.test_tasks import create
from tests.workflows.test_engineering_workflow import get_task

EDITABLE = {"command": "python -m pip install --user -e .", "when_exists": ["pyproject.toml"],
            "unless_exists": ["node_modules_never"]}


async def _python_profile(sf, **values):
    async with sf() as db:
        p = (await db.execute(select(ExecutionProfile).where(ExecutionProfile.name == "Python"))).scalar_one()
        for k, v in values.items():
            setattr(p, k, v)
        await db.commit()


async def _events(sf, kind):
    async with sf() as db:
        return (await db.execute(select(TaskEvent).where(TaskEvent.event_type == kind))).scalars().all()


async def test_dependency_step_requires_enabled_package_sources(authed, session_factory, fake_llm, fake_gitlab,
                                                                sandbox, make_deps):
    await _python_profile(session_factory, dependency_commands=[EDITABLE])
    task = await create(authed, options={"execution_mode": "autonomous"})
    assert await run_workflow(task["id"], None, make_deps()) == "interrupted"  # mandatory MR approval
    req = sandbox.requests[0]
    assert req.dependencies is None and all(c.kind != "dependencies" for c in req.commands)
    assert (await _events(session_factory, "test.dependencies_skipped"))[0].level == "warning"


async def test_dependency_step_runs_behind_the_allow_list(authed, session_factory, fake_llm, fake_gitlab, sandbox,
                                                          make_deps):
    resp = await authed.put("/api/v1/admin/package-sources", json={
        "enabled": True, "allowed_hosts": ["pypi.org", "files.pythonhosted.org"],
        "pip_index_url": "https://nexus.corp:8443/repository/pypi/simple"})
    assert resp.status_code == 200, resp.text
    await _python_profile(session_factory, dependency_commands=[EDITABLE])
    task = await create(authed, options={"execution_mode": "autonomous"})
    assert await run_workflow(task["id"], None, make_deps()) == "interrupted"
    req = sandbox.requests[0]
    assert req.commands[0].kind == "dependencies" and req.commands[0].argv[:4] == ["python", "-m", "pip", "install"]
    assert req.commands[1].kind == "test"
    d = req.dependencies
    assert d is not None and d.paths == [".codepilot/python"] and d.cache_scope == str((await get_task(session_factory, task["id"])).project_id)
    assert d.allowed_hosts == ["pypi.org", "files.pythonhosted.org", "nexus.corp:8443"]
    assert d.pip_index_url.startswith("https://nexus.corp")


async def test_dependency_install_policy_approval_pauses_for_a_human(authed, session_factory, fake_llm, fake_gitlab,
                                                                    sandbox, make_deps):
    await authed.put("/api/v1/admin/package-sources", json={"enabled": True})
    await _python_profile(session_factory, dependency_commands=[EDITABLE], package_install_policy="approval")
    task = await create(authed, options={"execution_mode": "autonomous"})
    assert await run_workflow(task["id"], None, make_deps()) == "interrupted"
    assert sandbox.requests == []  # waiting for the sensitive-command approval
    resp = await authed.get(f"/api/v1/tasks/{task['id']}")
    assert resp.json()["status"] == "awaiting_approval"


async def test_admin_api_validates_package_sources_and_profiles(authed):
    resp = await authed.get("/api/v1/admin/package-sources")
    assert resp.status_code == 200 and resp.json()["enabled"] is False and "pypi.org" in resp.json()["allowed_hosts"]
    assert (await authed.put("/api/v1/admin/package-sources", json={"enabled": True, "allowed_hosts": []})
            ).status_code == 422
    assert (await authed.put("/api/v1/admin/package-sources", json={"allowed_hosts": ["a b"]})).status_code == 422
    profiles = (await authed.get("/api/v1/admin/execution-profiles")).json()
    node = next(p for p in profiles if p["name"] == "Node.js")
    assert node["dependency_paths"] == ["node_modules"] and node["package_install_policy"] == "allow"
    body = {k: v for k, v in node.items() if k not in ("id", "created_at", "updated_at", "organization_id")}
    bad = await authed.put(f"/api/v1/admin/execution-profiles/{node['id']}", json={**body, "dependency_paths": ["../x"]})
    assert bad.status_code == 422
    bad = await authed.put(f"/api/v1/admin/execution-profiles/{node['id']}",
                           json={**body, "dependency_commands": [{"command": "npm ci; curl x"}]})
    assert bad.status_code == 422
    ok = await authed.put(f"/api/v1/admin/execution-profiles/{node['id']}", json=body)
    assert ok.status_code == 200, ok.text
