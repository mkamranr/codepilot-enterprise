"""Test harness.

* Real PostgreSQL (embedded via ``pgserver``) — migrations, row locks and LangGraph checkpoints run for real.
  Set TEST_DATABASE_URL to use an external Postgres instead (e.g. in CI with a postgres service).
* fakeredis for the notification bus.
* respx for GitLab and OpenAI-compatible HTTP APIs, using recorded fixtures in tests/fixtures.
"""

import asyncio
import io
import json
import os
import sys
import tarfile
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent
FIXTURES = ROOT / "fixtures"
_tmp = Path(tempfile.mkdtemp(prefix="codepilot-test-"))


def _database_url() -> str:
    if url := os.environ.get("TEST_DATABASE_URL"):
        return url
    import pgserver
    import psycopg

    srv = pgserver.get_server(str(ROOT.parent / ".pytest-pg"), cleanup_mode=None)
    base = srv.get_uri()
    with psycopg.connect(base, autocommit=True) as conn:
        # throwaway test cluster: durability is irrelevant, speed matters
        conn.execute("ALTER SYSTEM SET fsync = off")
        conn.execute("ALTER SYSTEM SET synchronous_commit = off")
        conn.execute("ALTER SYSTEM SET full_page_writes = off")
        conn.execute("SELECT pg_reload_conf()")
        conn.execute("DROP DATABASE IF EXISTS codepilot_test WITH (FORCE)")
        conn.execute("CREATE DATABASE codepilot_test")
    return base.rsplit("/", 1)[0] + "/codepilot_test"


_PG_URL = _database_url()
os.environ.update({
    "APP_ENV": "test",
    "APP_URL": "http://testserver",
    "DATABASE_URL": _PG_URL.replace("postgresql://", "postgresql+asyncpg://"),
    "ENCRYPTION_KEY": "test-encryption-key-material-0123456789",
    "SESSION_SECRET": "test-session-secret",
    "REPOSITORY_DATA_DIR": str(_tmp / "repositories"),
    "EXECUTION_DATA_DIR": str(_tmp / "execution"),
    "LOG_JSON": "false",
    "LOG_LEVEL": "WARNING",
    "RATE_LIMIT_ENABLED": "false",
    "METRICS_REFRESH_SECONDS": "0",
    "QDRANT_URL": ":memory:",
    "BOOTSTRAP_ADMIN_USERNAMES": "",
})

if sys.platform == "win32":
    # psycopg's async mode (LangGraph Postgres checkpointer) requires a selector event loop on Windows.
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

import fakeredis  # noqa: E402
import httpx  # noqa: E402
import respx  # noqa: E402
from alembic.config import Config  # noqa: E402
from asgi_lifespan import LifespanManager  # noqa: E402
from sqlalchemy import text  # noqa: E402

from alembic import command  # noqa: E402
from app.config import get_settings  # noqa: E402
from app.core.encryption import get_cipher  # noqa: E402
from app.database.base import Base  # noqa: E402
from app.database.session import dispose_engine, get_session_factory, init_engine  # noqa: E402

GITLAB = "https://gitlab.test"
GITLAB_API = f"{GITLAB}/api/v4"


def load_fixture(name: str):
    return json.loads((FIXTURES / "gitlab" / name).read_text(encoding="utf-8"))


def repo_archive(name: str = "billing-service", sha: str = "a1b2c3d4") -> bytes:
    """tar.gz in GitLab archive layout (single top-level folder)."""
    src = FIXTURES / "repos" / name
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for path in sorted(src.rglob("*")):
            if path.is_file():
                tar.add(path, arcname=f"{name}-{sha}-{sha}/{path.relative_to(src).as_posix()}")
    return buf.getvalue()


@pytest.fixture(scope="session", autouse=True)
def _migrate():
    cfg = Config(str(ROOT.parent / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT.parent / "alembic"))
    command.upgrade(cfg, "head")
    yield


@pytest.fixture(scope="session")
def pg_url() -> str:
    return _PG_URL


@pytest.fixture(autouse=True)
async def db_reset(_migrate):
    """Truncate all application tables and re-run bootstrap seeding before every test."""
    init_engine()
    async with get_session_factory()() as db:
        # DELETE (not TRUNCATE): TRUNCATE recreates relation files and is ~100x slower on small test tables.
        for table in reversed(Base.metadata.sorted_tables):
            await db.execute(table.delete())
        await db.execute(text("DO $$ BEGIN IF to_regclass('public.checkpoints') IS NOT NULL THEN "
                              "DELETE FROM checkpoint_writes; DELETE FROM checkpoint_blobs; DELETE FROM checkpoints; "
                              "END IF; END $$;"))
        await db.commit()
    from app.modules.administration.seeding import ensure_bootstrap

    async with get_session_factory()() as db:
        await ensure_bootstrap(db)
        await db.commit()
    yield
    await dispose_engine()


@pytest.fixture
def session_factory():
    return get_session_factory()


@pytest.fixture
async def gitlab_instance(session_factory):
    from sqlalchemy import select

    from app.database.models import GitLabInstance, Organization

    async with session_factory() as db:
        org = (await db.execute(select(Organization))).scalar_one()
        inst = GitLabInstance(organization_id=org.id, name="Test GitLab", base_url=GITLAB, api_url=GITLAB_API,
                              oauth_client_id="client-123", encrypted_client_secret=get_cipher().encrypt("s3cret"),
                              oauth_scopes=["api", "read_user"], is_primary=True, enabled=True)
        db.add(inst)
        await db.commit()
        return inst


@pytest.fixture
def gitlab_mock():
    """respx router pre-loaded with read-only GitLab fixtures. Tests add write routes as needed."""
    with respx.mock(assert_all_called=False, assert_all_mocked=True) as router:
        router.post(f"{GITLAB}/oauth/token").mock(return_value=httpx.Response(200, json=load_fixture("oauth_token.json")))
        router.get(f"{GITLAB_API}/user").mock(return_value=httpx.Response(200, json=load_fixture("user.json")))
        router.get(f"{GITLAB_API}/projects").mock(return_value=httpx.Response(
            200, json=load_fixture("projects.json"), headers={"x-total": "2", "x-next-page": ""}))
        router.get(f"{GITLAB_API}/projects/42").mock(return_value=httpx.Response(200, json=load_fixture("project_42.json")))
        router.get(f"{GITLAB_API}/projects/42/repository/branches").mock(
            return_value=httpx.Response(200, json=load_fixture("branches.json"), headers={"x-total": "2"}))
        router.get(f"{GITLAB_API}/projects/42/repository/branches/main").mock(
            return_value=httpx.Response(200, json=load_fixture("branch_main.json")))
        router.get(f"{GITLAB_API}/projects/42/protected_branches").mock(
            return_value=httpx.Response(200, json=load_fixture("protected_branches.json")))
        router.get(f"{GITLAB_API}/projects/42/repository/commits").mock(
            return_value=httpx.Response(200, json=load_fixture("commits.json")))
        router.get(f"{GITLAB_API}/projects/42/repository/tree").mock(
            return_value=httpx.Response(200, json=load_fixture("tree.json")))
        router.get(url__regex=rf"{GITLAB_API}/projects/42/repository/files/.*").mock(
            return_value=httpx.Response(200, json=load_fixture("file_discounts.json")))
        router.get(f"{GITLAB_API}/projects/42/issues").mock(
            return_value=httpx.Response(200, json=load_fixture("issues.json"), headers={"x-total": "2"}))
        router.get(f"{GITLAB_API}/projects/42/issues/7").mock(
            return_value=httpx.Response(200, json=load_fixture("issue_7.json")))
        router.get(f"{GITLAB_API}/projects/42/issues/7/notes").mock(
            return_value=httpx.Response(200, json=load_fixture("issue_7_notes.json")))
        router.get(f"{GITLAB_API}/projects/42/issues/7/related_merge_requests").mock(
            return_value=httpx.Response(200, json=[]))
        router.get(f"{GITLAB_API}/projects/42/merge_requests").mock(
            return_value=httpx.Response(200, json=load_fixture("merge_requests.json")))
        router.get(f"{GITLAB_API}/projects/42/repository/archive.tar.gz").mock(
            return_value=httpx.Response(200, content=repo_archive()))
        router.route(host="testserver").pass_through()
        yield router


@pytest.fixture
async def app(gitlab_instance):
    from app.main import create_app
    from app.workers.dispatcher import RecordingDispatcher

    application = create_app(dispatcher=RecordingDispatcher(), redis=fakeredis.aioredis.FakeRedis(decode_responses=True))
    async with LifespanManager(application):
        yield application


@pytest.fixture
async def client(app):
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as c:
        yield c


async def login(client: httpx.AsyncClient, gitlab_mock, user_fixture: str = "user.json") -> httpx.AsyncClient:
    """Run the full OAuth flow against the mocked GitLab and leave the client authenticated."""
    gitlab_mock.get(f"{GITLAB_API}/user").mock(return_value=httpx.Response(200, json=load_fixture(user_fixture)))
    resp = await client.get("/api/v1/auth/gitlab/login", params={"redirect": "/dashboard"})
    assert resp.status_code == 302, resp.text
    from urllib.parse import parse_qs, urlparse

    state = parse_qs(urlparse(resp.headers["location"]).query)["state"][0]
    resp = await client.get("/api/v1/auth/gitlab/callback", params={"code": "auth-code", "state": state})
    assert resp.status_code == 302, resp.text
    assert "error" not in resp.headers["location"], resp.headers["location"]
    csrf = client.cookies.get(get_settings().csrf_cookie_name)
    client.headers["x-csrf-token"] = csrf
    return client


@pytest.fixture
async def authed(client, gitlab_mock):
    return await login(client, gitlab_mock)
