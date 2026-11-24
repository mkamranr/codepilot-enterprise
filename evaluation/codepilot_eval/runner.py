"""Drives CodePilot through each scenario exactly as a user would, then scores the committed result.

Per scenario: the fake GitLab serves the scenario repository on ``main``; a GitLab user creates a task through
the API (supervised mode); the harness approves every approval request (plan, MR, sensitive commands) and records
it; the real LangGraph workflow runs with the configured LLM; tests run in the evaluation sandbox; afterwards the
commits CodePilot pushed are replayed onto the original repository and scored (scoring.py).
"""

import asyncio
import json
import shutil
import sys
import tempfile
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import parse_qs, urlparse

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "scripts" / "e2e"))

from .checks import LocalRunner  # noqa: E402
from .scenarios import Scenario  # noqa: E402
from .scoring import baseline, score  # noqa: E402

TERMINAL = {"completed", "failed", "cancelled"}


@dataclass
class ScenarioResult:
    scenario: str
    title: str
    category: str
    status: str
    correct: bool
    test_success: bool | None
    iterations: int
    changed_files: dict[str, str]
    unnecessary_files: list[str]
    missing_required_files: list[str]
    forbidden_violations: list[str]
    regressions: list[str]
    visible_baseline_passing: int
    review_findings: dict[str, int]
    tokens_input: int
    tokens_output: int
    duration_s: float
    llm_calls: int
    approvals: list[str]
    merge_request: bool
    hidden_failed_cases: list[str] = field(default_factory=list)
    error: str | None = None
    reported: dict = field(default_factory=dict)  # agent self-assessments - context only, never scored


class EvalSandbox:
    """SandboxRunner for evaluation: runs the workflow's validated commands on a copy of the workspace with the
    harness test runner (local processes or the Docker sandbox images, see checks.py)."""

    def __init__(self, runner: LocalRunner) -> None:
        self.runner = runner

    async def run(self, request):
        return await asyncio.to_thread(self._run, request)

    def _run(self, request):
        import subprocess

        from app.config import get_settings
        from app.modules.execution.result_collector import collect_junit, totals
        from app.modules.execution.schemas import CommandResult, SandboxResult

        src = get_settings().repository_data_dir / request.workspace
        results = []
        with tempfile.TemporaryDirectory(prefix="cp-eval-sandbox-") as tmp:
            work = Path(tmp) / "workspace"
            shutil.copytree(src, work, ignore=shutil.ignore_patterns(".git"))
            for cmd in request.commands:
                (work / ".codepilot").mkdir(exist_ok=True)
                for old in (work / ".codepilot").glob("*.xml"):
                    old.unlink()
                argv = self.runner.argv(" ".join(cmd.argv), work / ".codepilot" / "junit.xml")
                argv = [a for a in argv if not a.startswith("--junitxml=") or a == argv[-1]]
                start = time.monotonic()
                try:
                    proc = subprocess.run(argv, cwd=work, capture_output=True, text=True, encoding="utf-8",
                                          errors="replace", timeout=request.profile.timeout_seconds)
                    status = "passed" if proc.returncode == 0 else "failed"
                    code, output = proc.returncode, (proc.stdout or "") + (proc.stderr or "")
                except subprocess.TimeoutExpired:
                    status, code, output = "timeout", None, "[timeout]"
                cases = collect_junit(work / ".codepilot")
                t = totals(cases, output)
                results.append(CommandResult(
                    command=cmd.command, kind=cmd.kind, status=status, exit_code=code,
                    duration_ms=int((time.monotonic() - start) * 1000), output=output[-50_000:],
                    total=t["passed"] + t["failed"] + t["skipped"], passed=t["passed"], failed=t["failed"],
                    skipped=t["skipped"], cases=cases))
        return SandboxResult(run_id=request.run_id, results=results)


async def _login(client, gitlab_state) -> None:
    from app.config import get_settings

    resp = await client.get("/api/v1/auth/gitlab/login", params={"redirect": "/dashboard"})
    state = parse_qs(urlparse(resp.headers["location"]).query)["state"][0]
    resp = await client.get("/api/v1/auth/gitlab/callback", params={"code": "eval-code", "state": state})
    assert resp.status_code == 302 and "error" not in resp.headers["location"], resp.headers.get("location")
    client.headers["x-csrf-token"] = client.cookies.get(get_settings().csrf_cookie_name)


async def _collect(task_id: str) -> dict:
    from app.database.models import AgentExecution, CodeReview, EngineeringTask, ReviewFinding, TaskApproval, TestRun
    from app.database.session import get_session_factory
    from sqlalchemy import func, select

    tid = uuid.UUID(task_id)
    async with get_session_factory()() as db:
        task = await db.get(EngineeringTask, tid)
        last_iter = (await db.execute(select(func.max(TestRun.iteration)).where(TestRun.task_id == tid))).scalar()
        runs = (await db.execute(select(TestRun).where(TestRun.task_id == tid, TestRun.iteration == last_iter))
                ).scalars().all() if last_iter else []
        findings = (await db.execute(select(ReviewFinding.severity, func.count()).join(
            CodeReview, CodeReview.id == ReviewFinding.review_id).where(CodeReview.task_id == tid)
            .group_by(ReviewFinding.severity))).all()
        review = (await db.execute(select(CodeReview).where(CodeReview.task_id == tid)
                                   .order_by(CodeReview.iteration.desc()).limit(1))).scalar_one_or_none()
        approvals = (await db.execute(select(TaskApproval.approval_type).where(TaskApproval.task_id == tid)
                                      .order_by(TaskApproval.requested_at))).scalars().all()
        llm_calls = (await db.execute(select(func.count()).select_from(AgentExecution).where(
            AgentExecution.task_id == tid))).scalar_one()
        started, ended = task.execution_started_at, task.execution_completed_at
        return {
            "status": task.status, "iterations": task.coding_iterations,
            "tokens_input": int(task.tokens_input_total or 0), "tokens_output": int(task.tokens_output_total or 0),
            "duration_s": (ended - started).total_seconds() if started and ended else None,
            "test_success": all(r.status == "passed" for r in runs) if runs else None,
            "review_findings": {sev: n for sev, n in findings},
            "approvals": list(approvals), "agent_executions": llm_calls,
            "error": (task.error or {}).get("message") if task.error else None,
            "reported": {"review_status": review.status if review else None,
                         "review_summary": (review.summary or "")[:300] if review else None},
        }


async def _drive(client, scenario: Scenario, timeout: float, max_iterations: int, log) -> str:
    body = {"gitlab_project_id": 42, "task_type": scenario.task_type, "title": scenario.title,
            "description": scenario.description, "acceptance_criteria": scenario.acceptance_criteria,
            "base_branch": "main", "options": {"execution_mode": "supervised",
                                               "max_coding_iterations": max_iterations}}
    resp = await client.post("/api/v1/tasks", json=body)
    resp.raise_for_status()
    task_id = resp.json()["id"]
    deadline = time.monotonic() + timeout
    decided: set[str] = set()
    while time.monotonic() < deadline:
        task = (await client.get(f"/api/v1/tasks/{task_id}")).json()
        pending = task.get("pending_approval")
        if pending and pending["id"] not in decided:
            decided.add(pending["id"])
            log(f"    approve {pending['approval_type']}: {pending['title'][:80]}")
            r = await client.post(f"/api/v1/approvals/{pending['id']}/approve",
                                  json={"comment": "Approved by the evaluation harness.", "edited_plan": None})
            r.raise_for_status()
        elif task["status"] in TERMINAL:
            return task_id
        await asyncio.sleep(1.0)
    log(f"    timeout after {timeout:.0f}s - cancelling")
    await client.post(f"/api/v1/tasks/{task_id}/cancel")
    return task_id


async def run_scenarios(scenarios: list[Scenario], *, llm: dict | None, runner: LocalRunner, timeout: float,
                        max_iterations: int, llm_overrides: dict[str, dict] | None = None,
                        fake_port: int = 18091, log=print) -> list[ScenarioResult]:
    """``llm`` = real endpoint settings (see stack.seed); None = the fake LLM with ``llm_overrides[scenario]``."""
    import fakeredis
    import httpx
    import uvicorn
    from app.database.session import dispose_engine, init_engine
    from app.main import create_app
    from asgi_lifespan import LifespanManager
    from fakes import FakeState, create_fake_app
    from stack import InProcessDispatcher, seed

    fake_url = f"http://127.0.0.1:{fake_port}"
    init_engine()
    await seed(fake_url, llm)
    await dispose_engine()

    state = FakeState()
    default_responses = dict(state.llm_responses)
    fake_server = uvicorn.Server(uvicorn.Config(create_fake_app(state, public_url=fake_url), host="127.0.0.1",
                                                port=fake_port, log_level="warning"))
    fake_task = asyncio.create_task(fake_server.serve())
    while not fake_server.started:
        await asyncio.sleep(0.05)

    dispatcher = InProcessDispatcher(EvalSandbox(runner))
    app = create_app(dispatcher=dispatcher, redis=fakeredis.aioredis.FakeRedis(decode_responses=True))
    results: list[ScenarioResult] = []
    from app.config import get_settings

    try:
        async with LifespanManager(app), httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                                             base_url=get_settings().app_url, timeout=60) as client:
            await _login(client, state)
            for scenario in scenarios:
                log(f"[{scenario.id}] {scenario.title}")
                state.load_repo(scenario.repo)
                state.reset()
                state.llm_responses = {**default_responses, **((llm_overrides or {}).get(scenario.id) or {})}
                base = await asyncio.to_thread(baseline, scenario, runner)
                wall = time.monotonic()
                error = None
                try:
                    task_id = await _drive(client, scenario, timeout, max_iterations, log)
                    while dispatcher.jobs:
                        await asyncio.sleep(0.2)
                    info = await _collect(task_id)
                except Exception as exc:  # harness/API failure: record, continue with the next scenario
                    error = f"{type(exc).__name__}: {exc}"
                    info = {"status": "harness_error", "iterations": 0, "tokens_input": 0, "tokens_output": 0,
                            "duration_s": None, "test_success": None, "review_findings": {}, "approvals": [],
                            "agent_executions": 0, "error": error, "reported": {}}
                sc = await asyncio.to_thread(score, scenario, list(state.commits), runner, base)
                result = ScenarioResult(
                    scenario=scenario.id, title=scenario.title, category=scenario.category, status=info["status"],
                    correct=sc.correct and info["status"] == "completed", test_success=info["test_success"],
                    iterations=info["iterations"], changed_files=sc.changed_files,
                    unnecessary_files=sc.unnecessary_files, missing_required_files=sc.missing_required_files,
                    forbidden_violations=sc.forbidden_violations, regressions=sc.regressions,
                    visible_baseline_passing=sc.visible_baseline_passing, review_findings=info["review_findings"],
                    tokens_input=info["tokens_input"], tokens_output=info["tokens_output"],
                    duration_s=round(info["duration_s"] or (time.monotonic() - wall), 1),
                    llm_calls=len(state.llm_calls) if llm is None else info["agent_executions"],
                    approvals=info["approvals"], merge_request=bool(state.mrs),
                    hidden_failed_cases=sc.hidden_failed_cases[:10], error=info["error"] or error,
                    reported=info["reported"])
                results.append(result)
                log(f"    -> {result.status}, correct={result.correct}, files={sorted(result.changed_files)}, "
                    f"regressions={len(result.regressions)}, tokens={result.tokens_input}+{result.tokens_output}")
    finally:
        fake_server.should_exit = True
        await fake_task
    return results


def prepare_environment(database: str = "codepilot_eval") -> None:
    """Fresh embedded Postgres database + migrations; must run before the event loop starts."""
    import os

    from stack import configure_env, migrate

    configure_env(SimpleNamespace(port=18090, redis_port=16390), database=database)
    os.environ["LOG_LEVEL"] = os.environ.get("EVAL_LOG_LEVEL", "ERROR")
    migrate()


def load_overrides(scenarios: list[Scenario], variant: str = "selftest") -> dict[str, dict]:
    out = {}
    for s in scenarios:
        f = s.path / f"{variant}.json"
        if f.is_file():
            out[s.id] = json.loads(f.read_text(encoding="utf-8"))
    return out
