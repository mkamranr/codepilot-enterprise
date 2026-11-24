"""Every API route is protected: anonymous callers get 401, and every administration route refuses users
without administrative permissions (403). New routes are covered automatically."""

import re
import uuid

PUBLIC = {
    ("GET", "/api/v1/auth/instances"), ("GET", "/api/v1/auth/options"), ("POST", "/api/v1/auth/local/login"),
    ("GET", "/api/v1/auth/gitlab/login"), ("GET", "/api/v1/auth/gitlab/callback"),
}


def _routes(app):
    for path, ops in app.openapi()["paths"].items():
        if path.startswith("/api/v1"):
            for m in ops:
                if m.upper() not in ("HEAD", "OPTIONS", "PARAMETERS"):
                    yield m.upper(), path


def _concrete(path: str) -> str:
    return re.sub(r"\{[^}]+\}", lambda m: "42" if "gitlab" in path and "project" in m.group(0)
                  else str(uuid.uuid4()), path)


async def test_anonymous_requests_are_rejected_everywhere(app, client):
    checked = 0
    for method, path in _routes(app):
        if (method, path) in PUBLIC:
            continue
        resp = await client.request(method, _concrete(path), json={})
        assert resp.status_code == 401, f"{method} {path} -> {resp.status_code}"
        checked += 1
    assert checked > 60


async def test_admin_routes_refuse_non_admin_roles(app, as_user):
    clients = {role: await as_user(f"u_{role}", role) for role in ("developer", "reviewer", "viewer")}
    admin_routes = [(m, p) for m, p in _routes(app) if p.startswith("/api/v1/admin")]
    assert len(admin_routes) > 40
    for role, c in clients.items():
        for method, path in admin_routes:
            resp = await c.request(method, _concrete(path), json={})
            # the permission dependency runs before body validation, so the answer is always 403
            assert resp.status_code == 403, f"{role}: {method} {path} -> {resp.status_code}"


async def test_permission_denials_are_audited_once_per_window(as_user, session_factory):
    from sqlalchemy import select

    from app.database.models import AuditLog

    viewer = await as_user("vic", "viewer")
    for _ in range(3):
        assert (await viewer.get("/api/v1/admin/users")).status_code == 403
    async with session_factory() as db:
        rows = (await db.execute(select(AuditLog).where(AuditLog.action == "security.permission_denied")
                                 )).scalars().all()
    assert len(rows) == 1  # de-duplicated
    assert rows[0].user_id == viewer.user.id and rows[0].outcome == "denied"
    assert rows[0].resource_id == "GET /api/v1/admin/users" and rows[0].organization_id == viewer.user.organization_id


async def test_csrf_failures_are_rejected_and_audited(as_user, session_factory):
    from sqlalchemy import select

    from app.database.models import AuditLog

    dev = await as_user("dev")
    dev.headers.pop("x-csrf-token")
    resp = await dev.post("/api/v1/auth/logout")
    assert resp.status_code == 403 and resp.json()["error"]["code"] == "csrf_failed"
    from app.modules.security.events import reset_dedup

    reset_dedup()  # same caller + route within 30 s is recorded once
    dev.headers["x-csrf-token"] = "forged"
    dev.cookies.set("cp_csrf", "forged")  # double submit matches, but not the session's token
    resp = await dev.post("/api/v1/auth/logout")
    assert resp.status_code == 401 and resp.json()["error"]["code"] == "csrf_failed"
    async with session_factory() as db:
        n = len((await db.execute(select(AuditLog).where(AuditLog.action == "security.csrf_failed"))).scalars().all())
    assert n == 2


async def test_metrics_token(app, client, monkeypatch):
    from app.config import get_settings

    assert (await client.get("/metrics")).status_code == 200
    monkeypatch.setattr(get_settings(), "metrics_token", "scrape-secret-123")
    assert (await client.get("/metrics")).status_code == 401
    resp = await client.get("/metrics", headers={"authorization": "Bearer scrape-secret-123"})
    assert resp.status_code == 200 and "codepilot_security_events_total" in resp.text
