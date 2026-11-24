"""Local administrator sign-in, password change, GitLab sign-in toggle and lockout guard."""

import httpx
from sqlalchemy import select

from app.config import get_settings
from app.core.passwords import hash_password, password_problem, verify_password
from app.database.models import AuditLog, Organization, User
from app.modules.authentication.local_accounts import ensure_local_admin
from tests.conftest import GITLAB_API, load_fixture, login

ADMIN_PW = "correct-horse-battery"


async def make_admin(session_factory, username: str = "admin", password: str = ADMIN_PW) -> User:
    async with session_factory() as db:
        org = (await db.execute(select(Organization))).scalar_one()
        user = await ensure_local_admin(db, org.id, username, password)
        await db.commit()
        return user


async def local_login(client: httpx.AsyncClient, username: str = "admin", password: str = ADMIN_PW):
    resp = await client.post("/api/v1/auth/local/login", json={"username": username, "password": password,
                                                                "redirect": "/admin/configuration"})
    if resp.status_code == 200:
        client.headers["x-csrf-token"] = client.cookies.get(get_settings().csrf_cookie_name)
    return resp


def test_password_hashing():
    h = hash_password("s3cret-password!")
    assert h.startswith("scrypt$") and "s3cret" not in h
    assert verify_password("s3cret-password!", h)
    assert not verify_password("wrong", h)
    assert not verify_password("anything", None)
    assert not verify_password("anything", "garbage")
    assert password_problem("short") and password_problem("adminadminadmin", "adminadminadmin")
    assert password_problem("a-long-enough-password", "admin") is None


async def test_options_reflect_available_methods(client, session_factory):
    assert (await client.get("/api/v1/auth/options")).json() == {"local_login_enabled": False,
                                                                 "gitlab_login_enabled": True}
    await make_admin(session_factory)
    assert (await client.get("/api/v1/auth/options")).json()["local_login_enabled"] is True


async def test_local_admin_login_and_me(client, session_factory):
    await make_admin(session_factory)
    resp = await local_login(client)
    assert resp.status_code == 200 and resp.json() == {"ok": True, "redirect_to": "/admin/configuration"}
    me = (await client.get("/api/v1/auth/me")).json()
    assert me["username"] == "admin" and me["role"] == "super_admin"
    assert me["auth_method"] == "local" and me["has_password"] is True and me["gitlab_accounts"] == []
    assert "password" not in str({k: v for k, v in me.items() if k != "has_password"})
    # can configure GitLab from the UI
    put = await client.put("/api/v1/admin/gitlab", json={
        "name": "Corp GitLab", "base_url": "https://gitlab.corp.example", "oauth_client_id": "abc",
        "oauth_client_secret": "xyz", "enabled": True})
    assert put.status_code == 200, put.text
    assert put.json()["oauth_client_secret_set"] is True and put.json()["enabled"] is True


async def test_local_login_rejects_bad_credentials_and_audits(client, session_factory):
    await make_admin(session_factory)
    for username, pw in (("admin", "wrong-password"), ("nobody", ADMIN_PW)):
        resp = await local_login(client, username, pw)
        assert resp.status_code == 401 and resp.json()["error"]["code"] == "invalid_credentials"
    async with session_factory() as db:
        failed = (await db.execute(select(AuditLog).where(AuditLog.action == "auth.login_failed"))).scalars().all()
    assert len(failed) == 2


async def test_gitlab_user_cannot_use_password_login(client, gitlab_mock):
    await login(client, gitlab_mock)
    client.cookies.clear()
    assert (await local_login(client, "jdoe", "whatever-password")).status_code == 401


async def test_change_password(client, session_factory):
    await make_admin(session_factory)
    await local_login(client)
    bad = await client.post("/api/v1/auth/password", json={"current_password": "nope", "new_password": "x" * 20})
    assert bad.status_code == 401
    weak = await client.post("/api/v1/auth/password", json={"current_password": ADMIN_PW, "new_password": "short"})
    assert weak.status_code == 422 and weak.json()["error"]["code"] == "weak_password"
    ok = await client.post("/api/v1/auth/password", json={"current_password": ADMIN_PW,
                                                         "new_password": "a-brand-new-passphrase"})
    assert ok.status_code == 200
    assert (await client.get("/api/v1/auth/me")).status_code == 200  # current session survives
    client.cookies.clear()
    assert (await local_login(client)).status_code == 401
    assert (await local_login(client, password="a-brand-new-passphrase")).status_code == 200


async def test_disable_gitlab_requires_local_admin(client, gitlab_mock, session_factory):
    await login(client, gitlab_mock)  # first GitLab user = super admin, no local admin yet
    cfg = (await client.get("/api/v1/admin/gitlab")).json()
    body = {"name": cfg["name"], "base_url": cfg["base_url"], "oauth_client_id": cfg["oauth_client_id"],
            "enabled": False}
    blocked = await client.put("/api/v1/admin/gitlab", json=body)
    assert blocked.status_code == 422 and blocked.json()["error"]["code"] == "lockout_prevented"

    await make_admin(session_factory)
    assert (await client.put("/api/v1/admin/gitlab", json=body)).status_code == 200
    opts = (await client.get("/api/v1/auth/options")).json()
    assert opts == {"local_login_enabled": True, "gitlab_login_enabled": False}
    assert (await client.get("/api/v1/auth/instances")).json() == []
    start = await client.get("/api/v1/auth/gitlab/login")
    assert start.status_code == 302 and "error=gitlab_not_configured" in start.headers["location"]


async def test_gitlab_username_clash_with_local_admin(client, gitlab_mock, session_factory):
    await make_admin(session_factory, username="jdoe")
    gitlab_mock.get(f"{GITLAB_API}/user").mock(return_value=httpx.Response(200, json=load_fixture("user.json")))
    await login(client, gitlab_mock)
    me = (await client.get("/api/v1/auth/me")).json()
    assert me["username"] == "jdoe.gitlab" and me["auth_method"] == "gitlab"
    assert me["role"] != "super_admin"  # the local admin already exists, so no implicit first-user promotion


async def test_bootstrap_seeds_admin_from_settings_once(monkeypatch, session_factory):
    from app.modules.administration.seeding import ensure_bootstrap

    monkeypatch.setattr(get_settings(), "admin_password", ADMIN_PW)
    for _ in range(2):
        async with session_factory() as db:
            await ensure_bootstrap(db)
            await db.commit()
    async with session_factory() as db:
        admins = (await db.execute(select(User).where(User.password_hash.is_not(None)))).scalars().all()
    assert [u.username for u in admins] == ["admin"] and verify_password(ADMIN_PW, admins[0].password_hash)

    # a later env password does not overwrite a password changed in the UI
    monkeypatch.setattr(get_settings(), "admin_password", "another-password-here")
    async with session_factory() as db:
        await ensure_bootstrap(db)
        await db.commit()
        user = (await db.execute(select(User).where(User.username == "admin"))).scalar_one()
    assert verify_password(ADMIN_PW, user.password_hash)


async def test_manage_reset_admin_password(monkeypatch, capsys):
    from app import manage
    from app.database.session import get_session_factory

    monkeypatch.setenv("ADMIN_NEW_PASSWORD", "short")
    assert manage.main(["reset-admin-password"]) == 1  # rejected before touching the database
    assert "at least 12" in capsys.readouterr().err

    await manage.reset_admin_password("ops-admin", "recovered-passphrase")
    async with get_session_factory()() as db:
        user = (await db.execute(select(User).where(User.username == "ops-admin"))).scalar_one()
    assert user.role.name == "super_admin" and verify_password("recovered-passphrase", user.password_hash)
