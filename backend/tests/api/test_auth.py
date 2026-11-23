from urllib.parse import parse_qs, urlparse

import httpx
from sqlalchemy import select

from app.database.models import AuditLog, GitLabAccount, User
from tests.conftest import GITLAB, GITLAB_API, load_fixture, login


async def test_health_endpoints(client):
    assert (await client.get("/health/live")).json() == {"status": "alive"}
    ready = await client.get("/health/ready")
    assert ready.status_code == 200
    assert {c["name"] for c in ready.json()["required"]} == {"database", "redis"}
    metrics = await client.get("/metrics")
    assert metrics.status_code == 200
    # labelled by route template, not raw path
    assert 'codepilot_http_request_duration_seconds_count{method="GET",route="/health/ready",status="200"}' in metrics.text


async def test_login_redirects_to_gitlab_with_pkce_and_state(client, gitlab_mock):
    resp = await client.get("/api/v1/auth/gitlab/login")
    assert resp.status_code == 302
    url = urlparse(resp.headers["location"])
    q = parse_qs(url.query)
    assert f"{url.scheme}://{url.netloc}" == GITLAB and url.path == "/oauth/authorize"
    assert q["code_challenge_method"] == ["S256"] and len(q["code_challenge"][0]) >= 43
    assert q["redirect_uri"] == ["http://testserver/api/v1/auth/gitlab/callback"]
    assert q["scope"] == ["api read_user"]
    assert "client_secret" not in resp.headers["location"] and "s3cret" not in resp.headers["location"]


async def test_full_login_creates_user_session_and_encrypted_tokens(client, gitlab_mock, session_factory):
    await login(client, gitlab_mock)
    me = (await client.get("/api/v1/auth/me")).json()
    assert me["username"] == "jdoe"
    assert me["role"] == "super_admin"  # first user bootstraps as super admin
    assert me["gitlab_accounts"][0]["scopes"] == ["api", "read_user"]
    body = str(me)
    assert "gloas-test-access-token" not in body and "glrt-" not in body

    # PKCE verifier was sent on the token exchange
    token_call = next(c for c in gitlab_mock.calls if c.request.url.path == "/oauth/token")
    form = parse_qs(token_call.request.content.decode())
    assert form["grant_type"] == ["authorization_code"] and form["code_verifier"][0]

    async with session_factory() as db:
        account = (await db.execute(select(GitLabAccount))).scalar_one()
        assert account.access_token_encrypted.startswith("v1:")
        assert "gloas-test-access-token" not in account.access_token_encrypted
        assert (await db.execute(select(AuditLog).where(AuditLog.action == "auth.login"))).scalar_one()


async def test_second_user_gets_default_developer_role(client, gitlab_mock, app):
    await login(client, gitlab_mock)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as other:
        await login(other, gitlab_mock, "user_second.json")
        assert (await other.get("/api/v1/auth/me")).json()["role"] == "developer"


async def test_callback_rejects_state_mismatch(client, gitlab_mock):
    await client.get("/api/v1/auth/gitlab/login")
    resp = await client.get("/api/v1/auth/gitlab/callback", params={"code": "x", "state": "forged-state"})
    assert resp.status_code == 302 and "error=oauth_state_invalid" in resp.headers["location"]
    assert (await client.get("/api/v1/auth/me")).status_code == 401


async def test_callback_state_cannot_be_replayed(client, gitlab_mock):
    resp = await client.get("/api/v1/auth/gitlab/login")
    state = parse_qs(urlparse(resp.headers["location"]).query)["state"][0]
    first = await client.get("/api/v1/auth/gitlab/callback", params={"code": "c", "state": state})
    assert "error" not in first.headers["location"]
    client.cookies.set("cp_oauth_state", state, path="/api/v1/auth/gitlab")
    second = await client.get("/api/v1/auth/gitlab/callback", params={"code": "c", "state": state})
    assert "error=oauth_state_invalid" in second.headers["location"]


async def test_csrf_required_for_state_changing_requests(authed):
    token = authed.headers.pop("x-csrf-token")
    assert (await authed.post("/api/v1/auth/logout")).status_code == 403
    authed.headers["x-csrf-token"] = token
    assert (await authed.post("/api/v1/auth/logout")).status_code == 200
    assert (await authed.get("/api/v1/auth/me")).status_code == 401


async def test_open_redirect_is_prevented(client, gitlab_mock):
    resp = await client.get("/api/v1/auth/gitlab/login", params={"redirect": "//evil.test/x"})
    state = parse_qs(urlparse(resp.headers["location"]).query)["state"][0]
    resp = await client.get("/api/v1/auth/gitlab/callback", params={"code": "c", "state": state})
    assert resp.headers["location"] == "http://testserver/"


async def test_expired_token_is_refreshed_under_lock(authed, gitlab_mock, session_factory):
    from datetime import UTC, datetime, timedelta

    async with session_factory() as db:
        acc = (await db.execute(select(GitLabAccount))).scalar_one()
        acc.token_expires_at = datetime.now(UTC) - timedelta(minutes=1)
        await db.commit()
    refresh = gitlab_mock.post(f"{GITLAB}/oauth/token").mock(
        return_value=httpx.Response(200, json=load_fixture("oauth_refresh.json")))
    resp = await authed.get("/api/v1/gitlab/projects")
    assert resp.status_code == 200
    assert refresh.called
    sent = parse_qs(refresh.calls.last.request.content.decode())
    assert sent["grant_type"] == ["refresh_token"] and sent["refresh_token"] == ["glrt-test-refresh-token-0001"]
    # the GitLab call used the *new* token
    projects_call = next(c for c in gitlab_mock.calls if c.request.url.path == "/api/v4/projects")
    assert projects_call.request.headers["authorization"] == "Bearer gloas-test-access-token-0002"


async def test_revoked_gitlab_grant_requires_relogin(authed, gitlab_mock, session_factory):
    from datetime import UTC, datetime, timedelta

    async with session_factory() as db:
        acc = (await db.execute(select(GitLabAccount))).scalar_one()
        acc.token_expires_at = datetime.now(UTC) - timedelta(minutes=1)
        await db.commit()
    gitlab_mock.post(f"{GITLAB}/oauth/token").mock(return_value=httpx.Response(400, json={"error": "invalid_grant"}))
    resp = await authed.get("/api/v1/gitlab/projects")
    assert resp.status_code == 401 and resp.json()["error"]["code"] == "gitlab_token_expired"


async def test_disabled_user_cannot_use_session(authed, session_factory):
    async with session_factory() as db:
        u = (await db.execute(select(User))).scalar_one()
        u.is_active = False
        await db.commit()
    assert (await authed.get("/api/v1/auth/me")).status_code == 401


async def test_projects_listed_with_users_own_token(authed, gitlab_mock):
    resp = await authed.get("/api/v1/gitlab/projects", params={"search": "bill"})
    assert resp.status_code == 200
    data = resp.json()
    assert [p["name"] for p in data["items"]] == ["billing-service", "docs-portal"]
    assert data["items"][0]["access_level_name"] == "Developer"
    assert data["items"][1]["access_level_name"] == "Reporter"
    call = next(c for c in gitlab_mock.calls if c.request.url.path == "/api/v4/projects")
    assert call.request.url.params["membership"] == "true" and call.request.url.params["search"] == "bill"
    assert call.request.headers["authorization"] == "Bearer gloas-test-access-token-0001"


async def test_issue_detail_excludes_system_notes(authed, gitlab_mock):
    resp = await authed.get("/api/v1/gitlab/projects/42/issues/7")
    body = resp.json()
    assert body["title"].startswith("Discount above 100%")
    assert [c["id"] for c in body["comments"]] == [501, 502]


async def test_project_not_accessible_in_gitlab_returns_404(authed, gitlab_mock):
    gitlab_mock.get(f"{GITLAB_API}/projects/999").mock(return_value=httpx.Response(404, json={"message": "404 Project Not Found"}))
    resp = await authed.get("/api/v1/gitlab/projects/999")
    assert resp.status_code == 404 and resp.json()["error"]["code"] == "gitlab_not_found"


async def test_security_policy_restricts_projects(authed, gitlab_mock, session_factory):
    from app.database.models import Organization
    from app.modules.approvals.policy_engine import PolicyService

    async with session_factory() as db:
        org = (await db.execute(select(Organization))).scalar_one()
        await PolicyService(db).save(org.id, "security", {"allowed_project_ids": [43]}, project_id=None, user_id=None)
        await db.commit()
    resp = await authed.get("/api/v1/gitlab/projects/42")
    assert resp.status_code == 403 and resp.json()["error"]["code"] == "project_not_allowed"


async def test_file_content_is_decoded(authed, gitlab_mock):
    resp = await authed.get("/api/v1/gitlab/projects/42/repository/files",
                            params={"path": "billing/discounts.py", "ref": "main"})
    assert "def apply_discount" in resp.json()["content"]
