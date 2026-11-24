"""Audit viewer filters, export (CSV/JSON, audited, formula-safe), security overview, rate limiting."""

import csv
import io
import json
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import select, update

from app.database.models import AuditLog
from app.modules.audit.service import record_audit
from tests.security.conftest import default_org


async def _seed(session_factory, user_id):
    org = await default_org(session_factory)
    async with session_factory() as db:
        await record_audit(db, action="task.created", org_id=org.id, user_id=user_id, resource_type="engineering_task",
                           resource_id="t-1", metadata={"title": "=HYPERLINK(\"http://evil\")"})
        await record_audit(db, action="auth.login_failed", org_id=org.id, outcome="failure",
                           ip_address="203.0.113.9", metadata={"username": "bob"})
        old = await record_audit(db, action="config.updated", org_id=org.id, user_id=user_id,
                                 resource_type="security_policy")
        await db.flush()
        await db.execute(update(AuditLog).where(AuditLog.id == old.id)
                         .values(created_at=datetime.now(UTC) - timedelta(days=10)))
        await db.commit()


async def test_audit_filters(as_user, session_factory):
    auditor = await as_user("aud", "admin")
    await _seed(session_factory, auditor.user.id)

    async def items(**params):
        resp = await auditor.get("/api/v1/admin/audit-logs", params=params)
        assert resp.status_code == 200, resp.text
        return [a["action"] for a in resp.json()["items"]]

    assert await items(outcome="failure") == ["auth.login_failed"]
    assert await items(user="aud") == ["task.created", "config.updated"]
    assert await items(resource_type="engineering_task", resource_id="t-1") == ["task.created"]
    assert await items(q="203.0") == [] and await items(q="login") == ["auth.login_failed"]
    since = (datetime.now(UTC) - timedelta(days=1)).isoformat()
    assert "config.updated" not in await items(date_from=since)
    assert await items(date_to=since) == ["config.updated"]
    assert (await auditor.get("/api/v1/admin/audit-logs", params={"outcome": "maybe"})).status_code == 422
    page = (await auditor.get("/api/v1/admin/audit-logs", params={"per_page": 1})).json()
    assert page["total"] == 3 and page["next_page"] == 2


async def test_audit_export_csv_and_json(as_user, session_factory):
    auditor = await as_user("aud", "admin")
    await _seed(session_factory, auditor.user.id)
    resp = await auditor.get("/api/v1/admin/audit-logs/export", params={"format": "csv", "action": "task."})
    assert resp.status_code == 200 and resp.headers["content-type"].startswith("text/csv")
    assert "attachment" in resp.headers["content-disposition"] and resp.headers["cache-control"] == "no-store"
    rows = list(csv.DictReader(io.StringIO(resp.text)))
    assert [r["action"] for r in rows] == ["task.created"]
    assert not rows[0]["metadata"].startswith("=")  # JSON-encoded, never a live formula
    resp = await auditor.get("/api/v1/admin/audit-logs/export", params={"format": "json", "outcome": "failure"})
    data = json.loads(resp.text)
    assert [d["action"] for d in data] == ["auth.login_failed"] and data[0]["ip_address"] == "203.0.113.9"
    async with session_factory() as db:
        exports = (await db.execute(select(AuditLog).where(AuditLog.action == "audit.exported"))).scalars().all()
    assert len(exports) == 2 and exports[0].metadata_["format"] in ("csv", "json")
    viewer = await as_user("vic", "viewer")
    assert (await viewer.get("/api/v1/admin/audit-logs/export")).status_code == 403


async def test_csv_formula_cells_are_neutralised(as_user, session_factory):
    auditor = await as_user("aud", "admin")
    org = await default_org(session_factory)
    async with session_factory() as db:
        await record_audit(db, action="x", org_id=org.id, resource_type="=cmd|' /C calc'!A0", resource_id="+1")
        await db.commit()
    resp = await auditor.get("/api/v1/admin/audit-logs/export", params={"action": "x"})
    row = next(csv.DictReader(io.StringIO(resp.text)))
    assert row["resource_type"].startswith("'=") and row["resource_id"] == "'+1"


async def test_security_overview(as_user, session_factory):
    root = await as_user("root", "super_admin")
    await as_user("ann", "admin")
    await as_user("dev")
    await _seed(session_factory, root.user.id)
    viewer = await as_user("vic", "viewer")
    assert (await viewer.get("/api/v1/admin/users")).status_code == 403
    body = (await root.get("/api/v1/admin/security/overview")).json()
    assert body["counts"]["failed_logins"] == 1 and body["counts"]["permission_denied"] == 1
    assert {u["username"] for u in body["privileged_users"]} == {"root", "ann"}
    assert body["active_sessions"] == 4
    assert "203.0.113.9" in {i["ip_address"] for i in body["top_source_ips"]}
    assert body["encryption"]["secrets_on_retired_keys"] == 0 and body["encryption"]["primary_key_id"]
    assert {e["action"] for e in body["recent_events"]} == {"auth.login_failed", "security.permission_denied"}


@pytest.fixture
def limits_on(monkeypatch):
    from app.core import rate_limit

    monkeypatch.setattr(rate_limit, "ENABLED", True)
    yield rate_limit


async def test_rate_limit_dependency_returns_429_and_records_event(limits_on, session_factory):
    from app.main import create_app

    await limits_on.reset_storage()
    app: FastAPI = create_app(run_bootstrap=False)

    @app.get("/api/v1/_probe", dependencies=[limits_on.rate_limit("2/minute", "probe")])
    async def probe():
        return {"ok": True}

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver") as c:
        assert (await c.get("/api/v1/_probe")).status_code == 200
        assert (await c.get("/api/v1/_probe")).status_code == 200
        resp = await c.get("/api/v1/_probe")
        assert resp.status_code == 429 and resp.json()["error"]["code"] == "rate_limited"
        assert resp.json()["error"]["retryable"] is True
        # separate sessions have separate buckets
        c.cookies.set("cp_session", "another-session")
        assert (await c.get("/api/v1/_probe")).status_code == 200
    async with session_factory() as db:
        ev = (await db.execute(select(AuditLog).where(AuditLog.action == "security.rate_limited"))).scalar_one()
    assert ev.metadata_["scope"] == "probe" and ev.outcome == "denied"
    await limits_on.reset_storage()


def test_every_api_route_has_the_default_limit():
    from app.api.router import api_router

    assert api_router.dependencies, "default API rate limit missing"
