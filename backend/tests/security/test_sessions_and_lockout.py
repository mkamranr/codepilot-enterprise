"""Session policy (lifetime, idle timeout, concurrent sessions), session revocation and sign-in lockout."""

from datetime import UTC, datetime, timedelta

from sqlalchemy import select, update

from app.database.models import AuditLog, User, UserSession
from tests.api.test_local_auth import ADMIN_PW, local_login, make_admin
from tests.security.conftest import open_session


async def _policy(client, **changes):
    current = (await client.get("/api/v1/admin/access-policy")).json()["settings"]
    resp = await client.put("/api/v1/admin/access-policy", json={**current, **changes})
    assert resp.status_code == 200, resp.text
    return resp.json()["settings"]


async def test_access_policy_round_trip_shares_general_session_timeout(as_user):
    root = await as_user("root", "super_admin")
    body = (await root.get("/api/v1/admin/access-policy")).json()
    assert body["settings"]["session_lifetime_hours"] == 12 and body["settings"]["lockout_threshold"] == 5
    await _policy(root, session_lifetime_hours=8, idle_timeout_minutes=30)
    general = (await root.get("/api/v1/admin/settings")).json()
    assert general["session_timeout_hours"] == 8  # one value, edited from either screen
    general["session_timeout_hours"] = 6
    assert (await root.put("/api/v1/admin/settings", json=general)).status_code == 200
    assert (await root.get("/api/v1/admin/access-policy")).json()["settings"]["session_lifetime_hours"] == 6
    bad = await root.put("/api/v1/admin/access-policy", json={**body["settings"], "max_sessions_per_user": -1})
    assert bad.status_code == 422


async def test_general_settings_save_keeps_other_sections(as_user, session_factory):
    root = await as_user("root", "super_admin")
    await _policy(root, lockout_threshold=3)
    general = (await root.get("/api/v1/admin/settings")).json()
    general["application_name"] = "Pilot"
    general["default_execution_mode"] = "assisted"
    assert (await root.put("/api/v1/admin/settings", json=general)).status_code == 200
    assert (await root.get("/api/v1/admin/access-policy")).json()["settings"]["lockout_threshold"] == 3
    wf = (await root.get("/api/v1/admin/workflow-policies")).json()["effective"]
    assert wf["default_execution_mode"] == "assisted"  # General's default mode is the workflow policy's


async def test_lifetime_and_idle_timeout_apply_to_existing_sessions(as_user, session_factory):
    root = await as_user("root", "super_admin")
    dev = await as_user("dev")
    assert (await dev.get("/api/v1/auth/me")).status_code == 200
    await _policy(root, idle_timeout_minutes=15)
    async with session_factory() as db:
        await db.execute(update(UserSession).where(UserSession.user_id == dev.user.id)
                         .values(last_seen_at=datetime.now(UTC) - timedelta(minutes=20)))
        await db.commit()
    resp = await dev.get("/api/v1/auth/me")
    assert resp.status_code == 401 and resp.json()["error"]["code"] == "session_idle"

    other = await as_user("dev2")
    await _policy(root, idle_timeout_minutes=0, session_lifetime_hours=1)
    async with session_factory() as db:
        await db.execute(update(UserSession).where(UserSession.user_id == other.user.id)
                         .values(created_at=datetime.now(UTC) - timedelta(hours=2)))
        await db.commit()
    resp = await other.get("/api/v1/auth/me")
    assert resp.status_code == 401 and resp.json()["error"]["code"] == "session_expired"
    assert (await root.get("/api/v1/auth/me")).status_code == 200


async def test_new_sessions_use_policy_lifetime_and_concurrency_cap(as_user, app, session_factory):
    root = await as_user("root", "super_admin")
    await _policy(root, max_sessions_per_user=2, session_lifetime_hours=2)
    dev = await as_user("dev")
    c2 = await open_session(app, session_factory, dev.user)
    c3 = await open_session(app, session_factory, dev.user)
    try:
        assert (await dev.get("/api/v1/auth/me")).status_code == 401  # oldest ended
        assert (await c2.get("/api/v1/auth/me")).status_code == 200
        assert (await c3.get("/api/v1/auth/me")).status_code == 200
        async with session_factory() as db:
            s = (await db.execute(select(UserSession).where(UserSession.user_id == dev.user.id,
                                                            UserSession.revoked_at.is_(None)))).scalars().all()
        assert len(s) == 2 and all(x.expires_at - x.created_at == timedelta(hours=2) for x in s)
    finally:
        await c2.aclose()
        await c3.aclose()


async def test_admin_lists_and_revokes_a_users_sessions(as_user, app, session_factory):
    root = await as_user("root", "super_admin")
    dev = await as_user("dev")
    second = await open_session(app, session_factory, dev.user, ip="10.1.2.3", user_agent="Firefox")
    try:
        sessions = (await root.get(f"/api/v1/admin/users/{dev.user.id}/sessions")).json()
        assert len(sessions) == 2 and {s["ip_address"] for s in sessions} == {"10.0.0.5", "10.1.2.3"}
        one = next(s for s in sessions if s["user_agent"] == "Firefox")
        assert (await root.delete(f"/api/v1/admin/users/{dev.user.id}/sessions/{one['id']}")).status_code == 200
        assert (await second.get("/api/v1/auth/me")).status_code == 401
        assert (await dev.get("/api/v1/auth/me")).status_code == 200
        resp = await root.delete(f"/api/v1/admin/users/{dev.user.id}/sessions")
        assert resp.json() == {"revoked": 1}
        assert (await dev.get("/api/v1/auth/me")).status_code == 401
        # a developer cannot end other people's sessions
        dev2 = await as_user("dev2")
        assert (await dev2.delete(f"/api/v1/admin/users/{root.user.id}/sessions")).status_code == 403
        async with session_factory() as db:
            actions = [a.action for a in (await db.execute(select(AuditLog))).scalars()]
        assert actions.count("user.sessions_revoked") == 2
    finally:
        await second.aclose()


async def test_user_revokes_their_other_sessions(as_user, app, session_factory):
    dev = await as_user("dev")
    other = await open_session(app, session_factory, dev.user)
    try:
        listed = (await dev.get("/api/v1/auth/sessions")).json()
        assert len(listed) == 2 and sum(s["current"] for s in listed) == 1
        assert (await dev.post("/api/v1/auth/sessions/revoke-others")).json() == {"revoked": 1}
        assert (await other.get("/api/v1/auth/me")).status_code == 401
        assert (await dev.get("/api/v1/auth/me")).status_code == 200
    finally:
        await other.aclose()


async def test_disabling_a_user_ends_their_sessions(as_user):
    root = await as_user("root", "super_admin")
    dev = await as_user("dev")
    resp = await root.put(f"/api/v1/admin/users/{dev.user.id}", json={"is_active": False})
    assert resp.status_code == 200 and resp.json()["is_active"] is False
    assert (await dev.get("/api/v1/auth/me")).status_code == 401


async def test_lockout_after_repeated_failures_and_admin_unlock(client, as_user, session_factory):
    admin = await make_admin(session_factory)
    root = await as_user("root", "super_admin")
    await _policy(root, lockout_threshold=3, lockout_minutes=10)
    for _ in range(3):
        assert (await local_login(client, "admin", "wrong-password")).status_code == 401
    resp = await local_login(client)  # right password, but locked
    assert resp.status_code == 401 and resp.json()["error"]["code"] == "account_locked"

    users = (await root.get("/api/v1/admin/users", params={"status": "locked"})).json()["items"]
    assert [u["username"] for u in users] == ["admin"] and users[0]["locked_until"]
    overview = (await root.get("/api/v1/admin/security/overview")).json()
    assert overview["counts"]["failed_logins"] == 4 and overview["counts"]["account_lockouts"] == 1
    assert [u["username"] for u in overview["locked_users"]] == ["admin"]

    assert (await root.post(f"/api/v1/admin/users/{admin.id}/unlock")).status_code == 200
    assert (await local_login(client)).status_code == 200
    async with session_factory() as db:
        u = await db.get(User, admin.id)
        assert u.failed_login_count == 0 and u.locked_until is None
        actions = {a.action for a in (await db.execute(select(AuditLog))).scalars()}
    assert {"security.account_locked", "user.unlocked", "auth.login"} <= actions


async def test_lockout_expires_and_success_resets_counter(client, as_user, session_factory):
    admin = await make_admin(session_factory)
    root = await as_user("root", "super_admin")
    await _policy(root, lockout_threshold=2)
    await local_login(client, "admin", "nope-nope-nope")
    assert (await local_login(client)).status_code == 200  # counter reset by success
    client.cookies.clear()
    await local_login(client, "admin", "nope-nope-nope")
    assert (await local_login(client)).status_code == 200
    client.cookies.clear()
    for _ in range(2):
        await local_login(client, "admin", "nope-nope-nope")
    assert (await local_login(client, "admin", ADMIN_PW)).json()["error"]["code"] == "account_locked"
    async with session_factory() as db:
        await db.execute(update(User).where(User.id == admin.id)
                         .values(locked_until=datetime.now(UTC) - timedelta(seconds=1)))
        await db.commit()
    assert (await local_login(client)).status_code == 200


async def test_disabled_account_and_registration_closed_are_audited(client, gitlab_mock, as_user, session_factory):
    from tests.conftest import GITLAB_API, load_fixture

    root = await as_user("root", "super_admin")
    general = (await root.get("/api/v1/admin/settings")).json()
    assert (await root.put("/api/v1/admin/settings", json={**general, "registration_enabled": False})
            ).status_code == 200
    from urllib.parse import parse_qs, urlparse

    import httpx

    gitlab_mock.get(f"{GITLAB_API}/user").mock(return_value=httpx.Response(200, json=load_fixture("user.json")))
    resp = await client.get("/api/v1/auth/gitlab/login")
    state = parse_qs(urlparse(resp.headers["location"]).query)["state"][0]
    resp = await client.get("/api/v1/auth/gitlab/callback", params={"code": "c", "state": state})
    assert "error=registration_closed" in resp.headers["location"]
    async with session_factory() as db:
        failed = (await db.execute(select(AuditLog).where(AuditLog.action == "auth.login_failed"))).scalar_one()
    assert failed.outcome == "denied" and failed.metadata_["reason"] == "registration_closed"
