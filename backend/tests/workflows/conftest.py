"""Workflow test harness: a stateful fake of the GitLab write APIs, an OpenAI-compatible LLM fake served
through the real ``openai`` client (respx) and a stub sandbox runner implementing the production interface."""

import json
import re
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import unquote

import httpx
import pytest
from sqlalchemy import select

from app.database.models import AgentConfiguration, AIProvider, ModelProfile, Organization
from app.modules.execution.schemas import CommandResult, SandboxRequest, SandboxResult, TestCase
from app.workflows.deps import WorkflowDeps
from tests.conftest import FIXTURES, GITLAB_API, load_fixture

LLM_BASE = "http://llm.test/v1"


# --------------------------------------------------------------------------- LLM
# Canned structured outputs per response schema, shared with the E2E stack (scripts/e2e).
DEFAULT_RESPONSES: dict[str, Any] = json.loads((FIXTURES / "llm" / "engineering_task.json").read_text(encoding="utf-8"))


@dataclass
class FakeLLM:
    responses: dict[str, Any] = field(default_factory=lambda: dict(DEFAULT_RESPONSES))
    requests: list[dict] = field(default_factory=list)

    def calls(self, schema: str) -> list[dict]:
        return [r for r in self.requests if r["_schema"] == schema]

    def handler(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        schema = body["response_format"]["json_schema"]["name"]
        body["_schema"] = schema
        self.requests.append(body)
        payload = self.responses[schema]
        if callable(payload):
            payload = payload(body)
        if isinstance(payload, httpx.Response):
            return payload
        return httpx.Response(200, json={
            "id": f"chatcmpl-{len(self.requests)}", "object": "chat.completion", "created": 0,
            "model": body["model"],
            "choices": [{"index": 0, "finish_reason": "stop",
                         "message": {"role": "assistant", "content": json.dumps(payload)}}],
            "usage": {"prompt_tokens": 120, "completion_tokens": 40, "total_tokens": 160}})


# --------------------------------------------------------------------------- GitLab writes
@dataclass
class FakeGitLab:
    branches: dict[str, dict] = field(default_factory=dict)
    commits: list[dict] = field(default_factory=list)
    mrs: list[dict] = field(default_factory=list)
    notes: list[dict] = field(default_factory=list)

    def install(self, router) -> None:
        base_sha = load_fixture("branch_main.json")["commit"]["id"]

        def get_branch(request: httpx.Request, name: str) -> httpx.Response:
            name = unquote(name)
            if name == "main":
                return httpx.Response(200, json=load_fixture("branch_main.json"))
            if name in self.branches:
                return httpx.Response(200, json=self.branches[name])
            return httpx.Response(404, json={"message": "404 Branch Not Found"})

        def create_branch(request: httpx.Request) -> httpx.Response:
            params = dict(request.url.params)
            if not params:
                params = dict(httpx.QueryParams(request.content.decode()))
            name = params["branch"]
            assert params["ref"] == base_sha
            self.branches[name] = {"name": name, "protected": False, "default": False,
                                   "commit": {"id": base_sha, "message": "base"}}
            return httpx.Response(201, json=self.branches[name])

        def create_commit(request: httpx.Request) -> httpx.Response:
            body = json.loads(request.content)
            self.commits.append(body)
            sha = f"{len(self.commits):040x}"
            self.branches[body["branch"]]["commit"] = {"id": sha, "message": body["commit_message"]}
            return httpx.Response(201, json={**load_fixture("commit_created.json"), "id": sha,
                                             "message": body["commit_message"]})

        def list_mrs(request: httpx.Request) -> httpx.Response:
            src = request.url.params.get("source_branch")
            items = [m for m in self.mrs if src is None or m["source_branch"] == src]
            return httpx.Response(200, json=items)

        def create_mr(request: httpx.Request) -> httpx.Response:
            body = json.loads(request.content)
            mr = {**load_fixture("mr_created.json"), "title": body["title"], "description": body["description"],
                  "source_branch": body["source_branch"], "target_branch": body["target_branch"],
                  "iid": 15 + len(self.mrs)}
            self.mrs.append(mr)
            return httpx.Response(201, json=mr)

        def update_mr(request: httpx.Request, iid: str) -> httpx.Response:
            mr = next(m for m in self.mrs if m["iid"] == int(iid))
            mr.update({k: v for k, v in json.loads(request.content).items() if k in ("description", "title")})
            return httpx.Response(200, json=mr)

        def list_notes(request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, json=load_fixture("issue_7_notes.json") + self.notes)

        def create_note(request: httpx.Request) -> httpx.Response:
            note = {**load_fixture("issue_note_created.json"), "body": json.loads(request.content)["body"]}
            self.notes.append(note)
            return httpx.Response(201, json=note)

        p = f"{GITLAB_API}/projects/42"
        router.get(url__regex=rf"{re.escape(p)}/repository/branches/(?P<name>[^?]+)").mock(side_effect=get_branch)
        router.post(f"{p}/repository/branches").mock(side_effect=create_branch)
        router.post(f"{p}/repository/commits").mock(side_effect=create_commit)
        router.get(f"{p}/merge_requests").mock(side_effect=list_mrs)
        router.post(f"{p}/merge_requests").mock(side_effect=create_mr)
        router.put(url__regex=rf"{re.escape(p)}/merge_requests/(?P<iid>\d+)").mock(side_effect=update_mr)
        router.get(f"{p}/issues/7/notes").mock(side_effect=list_notes)
        router.post(f"{p}/issues/7/notes").mock(side_effect=create_note)


# --------------------------------------------------------------------------- sandbox
class StubSandbox:
    """Implements the SandboxRunner interface; production uses the isolated Docker sandbox worker."""

    def __init__(self) -> None:
        self.requests: list[SandboxRequest] = []
        self.outcomes: list[str] = []  # consumed per run; default "passed"
        self.raise_next: Exception | None = None

    async def run(self, request: SandboxRequest) -> SandboxResult:
        self.requests.append(request)
        if self.raise_next is not None:
            exc, self.raise_next = self.raise_next, None
            raise exc
        status = self.outcomes.pop(0) if self.outcomes else "passed"
        failed = 1 if status == "failed" else 0
        return SandboxResult(run_id=request.run_id, results=[CommandResult(
            command=c.command, kind=c.kind, status=status, exit_code=failed, duration_ms=1234,
            output="1 failed" if failed else "2 passed", total=2, passed=2 - failed, failed=failed,
            cases=[TestCase(name="test_discount_capped", classname="tests.test_discounts",
                            status="failed" if failed else "passed",
                            message="assert -50 == 0" if failed else None)]) for c in request.commands])


# --------------------------------------------------------------------------- fixtures
@pytest.fixture
async def llm_config(session_factory):
    """An administrator-configured OpenAI-compatible provider + model profile assigned to all LLM agents."""
    async with session_factory() as db:
        org = (await db.execute(select(Organization))).scalar_one()
        provider = AIProvider(organization_id=org.id, name="vLLM", base_url=LLM_BASE, timeout_seconds=30)
        db.add(provider)
        await db.flush()
        profile = ModelProfile(organization_id=org.id, provider_id=provider.id, name="Coder",
                               model_identifier="qwen2.5-coder-32b", context_window=32768,
                               max_output_tokens=4096, supports_structured_output=True)
        db.add(profile)
        await db.flush()
        for agent in (await db.execute(select(AgentConfiguration))).scalars():
            if (agent.configuration or {}).get("uses_llm", True):
                agent.model_profile_id = profile.id
        await db.commit()
        return profile.id


@pytest.fixture
def fake_llm(gitlab_mock, llm_config) -> FakeLLM:
    llm = FakeLLM()
    gitlab_mock.post(f"{LLM_BASE}/chat/completions").mock(side_effect=llm.handler)
    return llm


@pytest.fixture
def fake_gitlab(gitlab_mock) -> FakeGitLab:
    gl = FakeGitLab()
    gl.install(gitlab_mock)
    return gl


@pytest.fixture
def sandbox() -> StubSandbox:
    return StubSandbox()


@pytest.fixture
def make_deps(session_factory, pg_url, sandbox):
    """Fresh dependencies per call — each run_workflow builds a brand-new graph from the checkpoint,
    exactly like a new worker process would."""
    def factory() -> WorkflowDeps:
        return WorkflowDeps(session_factory=session_factory, sandbox=sandbox, psycopg_url=pg_url)
    return factory
