"""RBAC: no privilege escalation, last Super Admin protected, custom roles, self-change guards."""

from sqlalchemy import select

from app.core.permissions import P
from app.database.models import AuditLog, ConfigVersion, Role, User
from tests.security.conftest import make_user


async def _roles(client) -> dict[str, dict]:
    resp = await client.get("/api/v1/admin/roles")
    assert resp.status_code == 200, resp.text
    return {r["name"]: r for r in resp.json()["roles"]}


async def test_admin_cannot_demote_or_disable_a_super_admin(as_user, session_factory):
    await as_user("root", "super_admin")
    admin = await as_user("ann", "admin")
    root = (await _users(admin))["root"]
    for body in ({"role": "developer"}, {"is_active": False}):
        resp = await admin.put(f"/api/v1/admin/users/{root['id']}", json=body)
        assert resp.status_code == 403 and resp.json()["error"]["code"] == "privilege_escalation", resp.text
    # ...and cannot grant Super Admin either
    dev = await make_user(session_factory, "dave")
    resp = await admin.put(f"/api/v1/admin/users/{dev.id}", json={"role": "super_admin"})
    assert resp.status_code == 403


async def _users(client) -> dict[str, dict]:
    resp = await client.get("/api/v1/admin/users", params={"per_page": 200})
    assert resp.status_code == 200, resp.text
    return {u["username"]: u for u in resp.json()["items"]}


async def test_last_active_super_admin_is_protected(as_user):
    root = await as_user("root", "super_admin")
    other = await as_user("root2", "super_admin")
    # root2 may demote root while another super admin remains (root2 itself)
    users = await _users(other)
    resp = await other.put(f"/api/v1/admin/users/{users['root']['id']}", json={"role": "admin"})
    assert resp.status_code == 200, resp.text
    # now root2 is the last one: nobody can remove it, and it cannot change itself
    resp = await other.put(f"/api/v1/admin/users/{users['root2']['id']}", json={"role": "admin"})
    assert resp.status_code == 422 and resp.json()["error"]["code"] == "self_change"
    resp = await root.put(f"/api/v1/admin/users/{users['root2']['id']}", json={"is_active": False})
    assert resp.status_code == 403  # root is only an admin now


async def test_last_super_admin_guard(session_factory):
    """Defence in depth: even a Super Admin acting from outside the active set (e.g. a disabled account whose
    session is being torn down, or an operator script) cannot remove the last active Super Admin."""
    import pytest

    from app.core.exceptions import ConflictError
    from app.dependencies import CurrentUser
    from app.modules.security import rbac

    solo = await make_user(session_factory, "solo", "super_admin")
    ghost = await make_user(session_factory, "ghost", "super_admin", active=False)
    async with session_factory() as db:
        solo, ghost = await db.get(User, solo.id), await db.get(User, ghost.id)
        actor = CurrentUser(user=ghost, session=None, permissions=frozenset(ghost.role.permissions))
        viewer = (await db.execute(select(Role).where(Role.name == "viewer"))).scalar_one()
        for kw in ({"new_role": None, "deactivate": True}, {"new_role": viewer, "deactivate": False}):
            with pytest.raises(ConflictError) as err:
                await rbac.ensure_can_manage_user(db, actor, solo, **kw)
            assert err.value.code == "last_super_admin"
        assert await rbac.active_super_admins(db, solo.organization_id) == 1


async def test_cannot_grant_permissions_you_do_not_hold(as_user, session_factory):
    # a delegated user administrator: can manage users, but holds nothing else administrative
    async with session_factory() as db:
        org_id = (await db.execute(select(Role.organization_id).limit(1))).scalar_one()
        db.add(Role(organization_id=org_id, name="user_admin", display_name="User admin", is_system=False,
                    permissions=[P.USERS_VIEW.value, P.USERS_MANAGE.value, P.PROJECTS_VIEW.value,
                                 P.TASKS_VIEW.value, P.REVIEWS_VIEW.value]))
        await db.commit()
    ua = await as_user("ula", "user_admin")
    # create a role with a permission they lack
    resp = await ua.post("/api/v1/admin/roles", json={"name": "sneaky", "display_name": "Sneaky",
                                                      "permissions": [P.SETTINGS_MANAGE.value]})
    assert resp.status_code == 403 and resp.json()["error"]["code"] == "privilege_escalation"
    # cannot edit the role they hold (self-escalation)
    roles = await _roles(ua)
    assert roles["user_admin"]["editable"] is False
    resp = await ua.put(f"/api/v1/admin/roles/{roles['user_admin']['id']}",
                        json={"permissions": [P.USERS_VIEW.value, P.USERS_MANAGE.value, P.SETTINGS_MANAGE.value]})
    assert resp.status_code == 403
    # cannot edit a role holding more than they have, nor assign it to anyone
    resp = await ua.put(f"/api/v1/admin/roles/{roles['admin']['id']}", json={"permissions": []})
    assert resp.status_code == 403
    dev = await make_user(session_factory, "dora", "viewer")
    resp = await ua.put(f"/api/v1/admin/users/{dev.id}", json={"role": "admin"})
    assert resp.status_code == 403
    # but can assign roles within their own permissions
    resp = await ua.post("/api/v1/admin/roles", json={"name": "auditor_lite", "display_name": "Read only",
                                                      "permissions": [P.TASKS_VIEW.value]})
    assert resp.status_code == 201, resp.text
    resp = await ua.put(f"/api/v1/admin/users/{dev.id}", json={"role": "auditor_lite"})
    assert resp.status_code == 200 and resp.json()["role"] == "auditor_lite"
    # and cannot touch anyone holding more than they do (an admin, or a developer who can create tasks)
    for name, role in (("adam", "admin"), ("devin", "developer")):
        other = await make_user(session_factory, name, role)
        assert (await ua.put(f"/api/v1/admin/users/{other.id}", json={"is_active": False})).status_code == 403


async def test_custom_role_lifecycle_is_versioned_and_audited(as_user, session_factory):
    root = await as_user("root", "super_admin")
    resp = await root.post("/api/v1/admin/roles", json={
        "name": "Release_Manager", "display_name": "Release manager", "description": "Approves MRs",
        "permissions": [P.PROJECTS_VIEW.value, P.TASKS_VIEW.value, P.TASKS_APPROVE_MR.value]})
    assert resp.status_code == 201, resp.text
    role = resp.json()
    assert role["name"] == "release_manager" and role["is_system"] is False and role["deletable"] is True
    assert (await root.post("/api/v1/admin/roles", json={"name": "release_manager", "display_name": "x"})
            ).status_code == 409
    assert (await root.post("/api/v1/admin/roles", json={"name": "9bad name", "display_name": "x"})
            ).status_code == 422
    assert (await root.post("/api/v1/admin/roles", json={"name": "typo", "display_name": "x",
                                                         "permissions": ["tasks.delete_everything"]})).status_code == 422

    resp = await root.put(f"/api/v1/admin/roles/{role['id']}", json={
        "display_name": "Release managers", "permissions": [P.PROJECTS_VIEW.value, P.TASKS_VIEW.value]})
    assert resp.status_code == 200 and resp.json()["display_name"] == "Release managers"

    user = await make_user(session_factory, "rita", "release_manager")
    resp = await root.delete(f"/api/v1/admin/roles/{role['id']}")
    assert resp.status_code == 409 and resp.json()["error"]["code"] == "role_in_use"
    assert (await root.put(f"/api/v1/admin/users/{user.id}", json={"role": "viewer"})).status_code == 200
    assert (await root.delete(f"/api/v1/admin/roles/{role['id']}")).status_code == 200

    roles = await _roles(root)
    assert "release_manager" not in roles
    assert roles["super_admin"]["editable"] is False  # always all permissions
    assert (await root.delete(f"/api/v1/admin/roles/{roles['viewer']['id']}")).status_code == 409  # system role
    catalogue = (await root.get("/api/v1/admin/roles")).json()["catalogue"]
    assert {c["name"] for c in catalogue} == set(P) and all(c["label"] and c["group"] for c in catalogue)

    async with session_factory() as db:
        versions = (await db.execute(select(ConfigVersion).where(ConfigVersion.resource_type == "role")
                                     .order_by(ConfigVersion.created_at))).scalars().all()
        assert [v.action for v in versions] == ["created", "updated", "deleted"]
        assert versions[1].snapshot["permissions_removed"] == [P.TASKS_APPROVE_MR.value]
        assert (await db.execute(select(AuditLog).where(AuditLog.action == "user.updated"))).scalars().first()


async def test_role_changes_take_effect_on_the_next_request(as_user, session_factory):
    root = await as_user("root", "super_admin")
    viewer = await as_user("vic", "viewer")
    assert (await viewer.get("/api/v1/admin/audit-logs")).status_code == 403
    roles = await _roles(root)
    perms = roles["viewer"]["permissions"] + [P.AUDIT_VIEW.value]
    assert (await root.put(f"/api/v1/admin/roles/{roles['viewer']['id']}", json={"permissions": perms})
            ).status_code == 200
    assert (await viewer.get("/api/v1/admin/audit-logs")).status_code == 200


async def test_user_filters(as_user, session_factory):
    root = await as_user("root", "super_admin")
    await make_user(session_factory, "zed", "viewer", active=False)
    await make_user(session_factory, "yan", "viewer")
    body = (await root.get("/api/v1/admin/users", params={"role": "viewer"})).json()
    assert {u["username"] for u in body["items"]} == {"zed", "yan"}
    body = (await root.get("/api/v1/admin/users", params={"status": "disabled"})).json()
    assert [u["username"] for u in body["items"]] == ["zed"]
    body = (await root.get("/api/v1/admin/users", params={"search": "yan@corp"})).json()
    assert [u["username"] for u in body["items"]] == ["yan"]
    me = (await root.get("/api/v1/admin/users", params={"search": "root"})).json()["items"][0]
    assert me["active_sessions"] == 1 and me["is_local"] is False
