"""GitLab write operations: protected-branch refusal and idempotency on retry."""

import json

import httpx
import pytest
import respx

from app.agents.gitlab_agent import service as ga
from app.core.exceptions import AuthorizationError
from app.modules.gitlab.client import GitLabClient
from app.modules.repository_intelligence.workspace import FileChange

API = "https://gitlab.test/api/v4"
SHA = "a" * 40


def gl() -> GitLabClient:
    return GitLabClient(httpx.AsyncClient(base_url=API), "user-token")


def test_branch_naming():
    assert ga.branch_name("ai-agent/", 7, "Fix: Négative totals!!") == "ai-agent/7-fix-negative-totals"
    assert ga.branch_name("ai/", None, "") == "ai/task"


@respx.mock
async def test_refuses_protected_and_default_branches():
    respx.get(f"{API}/projects/1/protected_branches").mock(return_value=httpx.Response(200, json=[
        {"name": "release/*"}]))
    client = gl()
    for existing, desired in [("main", "ai-agent/x"), ("release/1.0", "ai-agent/x"), (None, "release/2.0"),
                              (None, "prod-hotfix")]:
        with pytest.raises(AuthorizationError):
            await ga.create_working_branch(client, 1, desired=desired, base_sha=SHA, existing=existing,
                                           default_branch="main", policy_patterns=["prod-*"])
    await client.aclose()


@respx.mock
async def test_branch_creation_avoids_foreign_branches_and_reuses_own():
    respx.get(f"{API}/projects/1/protected_branches").mock(return_value=httpx.Response(200, json=[]))
    respx.get(f"{API}/projects/1/repository/branches/ai-agent%2Fx").mock(return_value=httpx.Response(
        200, json={"name": "ai-agent/x", "commit": {"id": "someone-elses-work"}}))
    respx.get(f"{API}/projects/1/repository/branches/ai-agent%2Fx-2").mock(
        return_value=httpx.Response(404, json={"message": "404 Branch Not Found"}))
    create = respx.post(f"{API}/projects/1/repository/branches").mock(
        return_value=httpx.Response(201, json={"name": "ai-agent/x-2"}))
    client = gl()
    name, created = await ga.create_working_branch(client, 1, desired="ai-agent/x", base_sha=SHA, existing=None,
                                                   default_branch="main", policy_patterns=[])
    assert (name, created) == ("ai-agent/x-2", True) and create.call_count == 1
    assert create.calls[0].request.headers["authorization"] == "Bearer user-token"
    await client.aclose()


@respx.mock
async def test_commit_is_idempotent_via_marker():
    marker = "CodePilot-Task: t1\nCodePilot-Revision: 1"
    respx.get(f"{API}/projects/1/repository/branches/ai-agent%2Fx").mock(return_value=httpx.Response(
        200, json={"name": "ai-agent/x", "commit": {"id": "c1", "message": f"fix: x\n\n{marker}"}}))
    commit = respx.post(f"{API}/projects/1/repository/commits").mock(return_value=httpx.Response(201, json={"id": "c2"}))
    client = gl()
    change = FileChange("a.py", "modified", "x", "y", "", 1, 1)
    sha = await ga.commit_changes(client, 1, branch="ai-agent/x", changes=[change], message="fix: x", marker=marker,
                                  protected_check=lambda b: None)
    assert sha == "c1" and commit.call_count == 0
    await client.aclose()


async def test_commit_guard_blocks_protected_branch():
    def guard(branch):
        raise AuthorizationError("protected", code="protected_branch")

    with pytest.raises(AuthorizationError):
        await ga.commit_changes(None, 1, branch="main", changes=[], message="m", marker="x",  # type: ignore[arg-type]
                                protected_check=guard)


def test_commit_actions():
    actions = ga.commit_actions([FileChange("a.py", "added", None, "n", "", 1, 0),
                                 FileChange("b.py", "modified", "o", "n", "", 1, 1),
                                 FileChange("c.py", "deleted", "o", None, "", 0, 1)])
    assert [a["action"] for a in actions] == ["create", "update", "delete"] and "content" not in actions[2]


@respx.mock
async def test_existing_mr_is_updated_not_duplicated():
    respx.get(f"{API}/projects/1/merge_requests").mock(return_value=httpx.Response(200, json=[
        {"iid": 9, "target_branch": "main", "source_branch": "ai-agent/x"}]))
    create = respx.post(f"{API}/projects/1/merge_requests").mock(return_value=httpx.Response(201, json={}))
    upd = respx.put(f"{API}/projects/1/merge_requests/9").mock(return_value=httpx.Response(200, json={"iid": 9}))
    client = gl()
    mr = await ga.create_or_update_mr(client, 1, source="ai-agent/x", target="main", title="t", description="d",
                                      labels=["ai-generated"])
    assert mr["iid"] == 9 and create.call_count == 0
    assert json.loads(upd.calls[0].request.content)["description"] == "d"
    await client.aclose()


@respx.mock
async def test_issue_comment_posted_once():
    respx.get(f"{API}/projects/1/issues/7/notes").mock(return_value=httpx.Response(200, json=[
        {"body": "done <!-- codepilot-task:t1:mr -->"}]))
    post = respx.post(f"{API}/projects/1/issues/7/notes").mock(return_value=httpx.Response(201, json={}))
    client = gl()
    assert await ga.comment_once(client, 1, 7, "hello", marker="codepilot-task:t1:mr") is False
    assert post.call_count == 0
    await client.aclose()
