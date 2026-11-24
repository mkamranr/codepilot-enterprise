"""Tenant isolation: an administrator of one organization cannot see or change another organization's data,
even with full permissions and correct ids."""

from sqlalchemy import select

from app.database.models import AuditLog, EngineeringTask, Organization, Project, Role, User
from app.modules.audit.service import record_audit
from tests.api.test_tasks import create
from tests.security.conftest import make_org, make_user


async def test_cross_organization_access_is_refused(authed, as_user, session_factory):
    task = await create(authed)  # org "default": a task, a project, an audit trail
    async with session_factory() as db:
        default = (await db.execute(select(Organization).where(Organization.slug == "default"))).scalar_one()
        project = (await db.execute(select(Project))).scalars().first()
        victim = (await db.execute(select(User).where(User.organization_id == default.id))).scalars().first()
        victim_role = (await db.execute(select(Role).where(Role.organization_id == default.id,
                                                           Role.name == "viewer"))).scalar_one()
        await record_audit(db, action="test.marker", org_id=default.id, metadata={"secret": "org-a"})
        await db.commit()

    other = await make_org(session_factory, "other")
    intruder = await as_user("mallory", "super_admin", org_id=other.id)

    # by-id lookups
    assert (await intruder.get(f"/api/v1/tasks/{task['id']}")).status_code == 404
    assert (await intruder.post(f"/api/v1/tasks/{task['id']}/cancel")).status_code == 404
    assert (await intruder.get(f"/api/v1/projects/{project.id}/index/status")).status_code == 404
    assert (await intruder.put(f"/api/v1/admin/users/{victim.id}", json={"is_active": False})).status_code == 404
    assert (await intruder.get(f"/api/v1/admin/users/{victim.id}/sessions")).status_code == 404
    assert (await intruder.delete(f"/api/v1/admin/users/{victim.id}/sessions")).status_code == 404
    assert (await intruder.put(f"/api/v1/admin/roles/{victim_role.id}", json={"permissions": []})).status_code == 404
    assert (await intruder.delete(f"/api/v1/admin/roles/{victim_role.id}")).status_code == 404
    # cannot assign another organization's custom role by name either (names resolve within the org)
    # listings only show the caller's organization
    users = (await intruder.get("/api/v1/admin/users")).json()["items"]
    assert [u["username"] for u in users] == ["mallory"]
    assert all(r["user_count"] <= 1 for r in (await intruder.get("/api/v1/admin/roles")).json()["roles"])
    audit = (await intruder.get("/api/v1/admin/audit-logs", params={"per_page": 200})).json()["items"]
    assert not any(a["action"] in ("test.marker", "task.created") for a in audit)
    export = (await intruder.get("/api/v1/admin/audit-logs/export", params={"format": "json"})).json()
    assert not any(a["action"] == "test.marker" for a in export)
    assert (await intruder.get("/api/v1/tasks")).json()["items"] == []
    overview = (await intruder.get("/api/v1/admin/security/overview")).json()
    assert [u["username"] for u in overview["privileged_users"]] == ["mallory"]

    async with session_factory() as db:
        t = await db.get(EngineeringTask, task["id"])
        v = await db.get(User, victim.id)
        assert t.status != "cancelled" and v.is_active and (await db.get(Role, victim_role.id)) is not None
        assert (await db.execute(select(AuditLog).where(AuditLog.action == "test.marker"))).scalar_one()


async def test_admin_actions_stay_inside_the_organization(as_user, session_factory):
    other = await make_org(session_factory, "beta")
    root = await as_user("root", "super_admin")
    outsider = await make_user(session_factory, "olga", "viewer", org_id=other.id)
    assert (await root.post(f"/api/v1/admin/users/{outsider.id}/unlock")).status_code == 404
    resp = await root.post("/api/v1/admin/roles", json={"name": "ops", "display_name": "Ops", "permissions": []})
    assert resp.status_code == 201
    async with session_factory() as db:
        role = (await db.execute(select(Role).where(Role.name == "ops"))).scalar_one()
        assert role.organization_id == root.user.organization_id
