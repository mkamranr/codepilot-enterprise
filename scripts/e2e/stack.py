"""End-to-end stack without Docker: the real backend (API + LangGraph workflow) and the built UI on one port,
with fake GitLab / LLM servers, embedded PostgreSQL and an in-memory Redis.

    cd frontend && npm run build
    cd backend && uv run python ../scripts/e2e/stack.py          # then, in another terminal:
    cd frontend && node e2e/run.mjs

or simply ``make e2e`` / ``scripts/dev.ps1 e2e``, which does all of it.

What is real: HTTP API, sessions/CSRF/RBAC, OAuth flow (browser redirects through the fake GitLab), database
(migrated from scratch), workflow graph with Postgres checkpoints, approvals, audit log, live events, the
production UI bundle. What is faked: GitLab and the LLM (HTTP fakes in fakes.py) and the sandbox (a stub runner
reporting passing tests - Docker isolation is covered by the sandbox worker's own tests). Workflows run in the
API process instead of a Celery worker, through the same ``run_workflow`` entry point the worker uses.
"""

import argparse
import asyncio
import os
import sys
import tempfile
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BACKEND = ROOT / "backend"
sys.path.insert(0, str(BACKEND))
sys.path.insert(0, str(Path(__file__).resolve().parent))

ADMIN_USER, ADMIN_PASSWORD = "admin", "E2e-admin-password-1"


def configure_env(args, database: str = "codepilot_e2e") -> str:
    import pgserver
    import psycopg

    pg = pgserver.get_server(str(ROOT / ".e2e-pg"), cleanup_mode="stop")
    base = pg.get_uri()
    with psycopg.connect(base, autocommit=True) as conn:
        conn.execute(f'DROP DATABASE IF EXISTS "{database}" WITH (FORCE)')
        conn.execute(f'CREATE DATABASE "{database}"')
    db_url = base.rsplit("/", 1)[0] + f"/{database}"
    tmp = Path(tempfile.mkdtemp(prefix="codepilot-e2e-"))
    os.environ.update({
        "APP_ENV": "development",
        "APP_URL": f"http://127.0.0.1:{args.port}",
        "DATABASE_URL": db_url.replace("postgresql://", "postgresql+asyncpg://"),
        "REDIS_URL": f"redis://127.0.0.1:{args.redis_port}/0",
        "ENCRYPTION_KEY": "e2e-encryption-key-material-0123456789",
        "SESSION_SECRET": "e2e-session-secret",
        "REPOSITORY_DATA_DIR": str(tmp / "repositories"),
        "EXECUTION_DATA_DIR": str(tmp / "execution"),
        "RATE_LIMIT_ENABLED": "false",
        "METRICS_REFRESH_SECONDS": "0",
        "QDRANT_URL": ":memory:",
        "BOOTSTRAP_ADMIN_USERNAMES": "",
        "LOG_JSON": "false",
        "LOG_LEVEL": os.environ.get("E2E_LOG_LEVEL", "WARNING"),
    })
    return db_url


def migrate() -> None:
    from alembic.config import Config

    from alembic import command

    cfg = Config(str(BACKEND / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND / "alembic"))
    command.upgrade(cfg, "head")


async def seed(fake_url: str, llm: dict | None = None) -> None:
    """What an administrator does once after installation: local admin, GitLab sign-in, AI provider + model.

    ``llm`` (base_url, model, api_key, context_window, max_output_tokens, temperature, structured_output,
    timeout_seconds) points the agents at a real OpenAI-compatible endpoint; default: the fake at ``fake_url``.
    """
    from sqlalchemy import select

    from app.core.encryption import get_cipher
    from app.database.models import AgentConfiguration, AIProvider, GitLabInstance, ModelProfile, Organization
    from app.database.session import get_session_factory
    from app.modules.administration.seeding import ensure_bootstrap
    from app.modules.authentication.local_accounts import ensure_local_admin

    llm = {"base_url": f"{fake_url}/v1", "model": "e2e-coder", **(llm or {})}
    async with get_session_factory()() as db:
        await ensure_bootstrap(db)
        org = (await db.execute(select(Organization).where(Organization.slug == "default"))).scalar_one()
        await ensure_local_admin(db, org.id, ADMIN_USER, ADMIN_PASSWORD, reset_password=True)
        db.add(GitLabInstance(organization_id=org.id, name="E2E GitLab", base_url=fake_url,
                              api_url=f"{fake_url}/api/v4", oauth_client_id="e2e-client",
                              encrypted_client_secret=get_cipher().encrypt("e2e-secret"),
                              oauth_scopes=["api", "read_user"], is_primary=True, enabled=True))
        provider = AIProvider(organization_id=org.id, name="Evaluation LLM" if llm.get("api_key") else "E2E LLM",
                              base_url=llm["base_url"], timeout_seconds=int(llm.get("timeout_seconds", 300)),
                              encrypted_api_key=get_cipher().encrypt(llm["api_key"]) if llm.get("api_key") else None)
        db.add(provider)
        await db.flush()
        profile = ModelProfile(organization_id=org.id, provider_id=provider.id, name=llm["model"],
                               model_identifier=llm["model"], context_window=int(llm.get("context_window", 32768)),
                               max_output_tokens=int(llm.get("max_output_tokens", 4096)),
                               temperature=float(llm.get("temperature", 0.2)),
                               supports_structured_output=bool(llm.get("structured_output", True)))
        db.add(profile)
        await db.flush()
        for agent in (await db.execute(select(AgentConfiguration))).scalars():
            if (agent.configuration or {}).get("uses_llm", True):
                agent.model_profile_id = profile.id
        await db.commit()


class PassingSandbox:
    """SandboxRunner stand-in: every command passes with two tests."""

    async def run(self, request):
        from app.modules.execution.schemas import CommandResult, SandboxResult, TestCase

        return SandboxResult(run_id=request.run_id, results=[CommandResult(
            command=c.command, kind=c.kind, status="passed", exit_code=0, duration_ms=850, output="2 passed",
            total=2, passed=2, failed=0, skipped=0,
            cases=[TestCase(name="test_discount_capped", classname="tests.test_discounts", status="passed")])
            for c in request.commands])


class InProcessDispatcher:
    """Runs workflow jobs as asyncio tasks of the API process (Celery's job in production)."""

    def __init__(self, sandbox) -> None:
        self.sandbox = sandbox
        self.jobs: set[asyncio.Task] = set()

    def _spawn(self, coro) -> None:
        job = asyncio.get_event_loop().create_task(coro)
        self.jobs.add(job)
        job.add_done_callback(self.jobs.discard)

    async def _run(self, task_id: str, resume) -> None:
        from app.config import get_settings
        from app.database.session import get_session_factory
        from app.workflows.deps import WorkflowDeps
        from app.workflows.runner import run_workflow

        deps = WorkflowDeps(session_factory=get_session_factory(), sandbox=self.sandbox,
                            psycopg_url=get_settings().psycopg_database_url)
        try:
            outcome = await run_workflow(task_id, resume, deps)
            print(f"[e2e] workflow {task_id}: {outcome}", flush=True)
        except Exception as exc:  # surfaced in the task timeline by the workflow itself; log for the runner
            print(f"[e2e] workflow {task_id} raised {type(exc).__name__}: {exc}", flush=True)

    def start(self, task_id: str) -> None:
        self._spawn(self._run(task_id, None))

    def resume(self, task_id: str, resume) -> None:
        self._spawn(self._run(task_id, resume))

    def index(self, index_id: str) -> None:
        from app.database.session import get_session_factory
        from app.modules.repository_intelligence.indexer import RepositoryIndexer

        self._spawn(RepositoryIndexer(get_session_factory()).run(index_id))


def spa(dist: Path):
    """Static UI with index.html fallback - what nginx does in production."""
    from starlette.exceptions import HTTPException
    from starlette.responses import FileResponse
    from starlette.staticfiles import StaticFiles

    class SPAStatic(StaticFiles):
        async def get_response(self, path, scope):
            try:
                return await super().get_response(path, scope)
            except HTTPException as exc:
                if exc.status_code != 404:
                    raise
                return FileResponse(dist / "index.html")

    return SPAStatic(directory=dist, html=True)


async def main_async(args) -> None:
    import uvicorn
    from fakeredis import TcpFakeServer
    from fakes import FakeState, create_fake_app

    from app.main import create_app

    redis = TcpFakeServer(("127.0.0.1", args.redis_port), server_type="redis")
    threading.Thread(target=redis.serve_forever, daemon=True).start()

    fake_url = f"http://127.0.0.1:{args.fake_port}"
    from app.database.session import dispose_engine, init_engine

    init_engine()
    await seed(fake_url)
    await dispose_engine()

    dist = ROOT / "frontend" / "dist"
    if not (dist / "index.html").exists():
        raise SystemExit("frontend/dist is missing - run `npm run build` in frontend/ first")
    backend = create_app(dispatcher=InProcessDispatcher(PassingSandbox()))
    static = spa(dist)

    async def site(scope, receive, send):
        if scope["type"] == "lifespan" or scope["path"].startswith(("/api", "/health", "/metrics")):
            return await backend(scope, receive, send)
        return await static(scope, receive, send)

    fake_app = create_fake_app(FakeState(), public_url=fake_url)
    servers = [uvicorn.Server(uvicorn.Config(site, host="127.0.0.1", port=args.port, log_level="warning")),
               uvicorn.Server(uvicorn.Config(fake_app, host="127.0.0.1", port=args.fake_port, log_level="warning"))]
    print(f"[e2e] CodePilot on http://127.0.0.1:{args.port} (admin: {ADMIN_USER} / {ADMIN_PASSWORD}), "
          f"fakes on {fake_url}", flush=True)
    try:
        await asyncio.gather(*(s.serve() for s in servers))
    finally:
        redis.shutdown()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", type=int, default=18080)
    ap.add_argument("--fake-port", type=int, default=18081)
    ap.add_argument("--redis-port", type=int, default=16379)
    args = ap.parse_args()
    configure_env(args)
    migrate()  # alembic's async env runs its own event loop, so before ours starts
    loop_factory = asyncio.SelectorEventLoop if sys.platform == "win32" else None  # psycopg async on Windows
    try:
        asyncio.run(main_async(args), loop_factory=loop_factory)
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
