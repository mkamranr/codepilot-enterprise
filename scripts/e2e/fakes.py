"""HTTP fakes for end-to-end runs: a stateful GitLab (OAuth + the REST endpoints CodePilot uses) and an
OpenAI-compatible LLM endpoint returning canned structured outputs per response schema.

Both are served by one FastAPI app (see stack.py). Data comes from the recorded fixtures in
backend/tests/fixtures, so the E2E run sees the same GitLab shapes as the backend tests. ``GET /_state`` exposes
what CodePilot wrote (branches, commits, merge requests, notes, LLM calls) for assertions; anything CodePilot
calls that is not implemented is answered with 404 and listed under ``unhandled``.
"""

import base64
import hashlib
import io
import json
import tarfile
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, unquote, urlencode

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, RedirectResponse, Response

FIXTURES = Path(__file__).resolve().parents[2] / "backend" / "tests" / "fixtures"


def fixture(name: str) -> Any:
    return json.loads((FIXTURES / "gitlab" / name).read_text(encoding="utf-8"))


def repo_files(src: Path) -> list[Path]:
    return [p for p in sorted(src.rglob("*")) if p.is_file() and "__pycache__" not in p.parts
            and "node_modules" not in p.parts and ".pytest_cache" not in p.parts]


def repo_sha(src: Path) -> str:
    """Content hash of a repository directory, used as the fake commit id of ``main``."""
    h = hashlib.sha1()  # noqa: S324 - a git-like id, not security
    for path in repo_files(src):
        h.update(path.relative_to(src).as_posix().encode() + b"\0" + path.read_bytes())
    return h.hexdigest()


def repo_archive(src: Path, sha: str) -> bytes:
    """tar.gz in GitLab archive layout (single top-level folder)."""
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for path in repo_files(src):
            tar.add(path, arcname=f"{src.name}-{sha[:8]}-{sha}/{path.relative_to(src).as_posix()}")
    return buf.getvalue()


class FakeState:
    """Everything the fakes serve and record. ``repo_dir`` is the repository on ``main`` (default: the backend
    test fixture billing-service); the evaluation harness swaps it per scenario with ``load_repo``."""

    def __init__(self, llm_responses: dict[str, Any] | None = None, repo_dir: Path | None = None) -> None:
        self.load_repo(repo_dir or FIXTURES / "repos" / "billing-service")
        self.branches: dict[str, dict] = {}
        self.commits: list[dict] = []
        self.mrs: list[dict] = []
        self.notes: list[dict] = []
        self.llm_calls: list[dict] = []
        self.unhandled: list[str] = []
        self.llm_responses = llm_responses or json.loads(
            (FIXTURES / "llm" / "engineering_task.json").read_text(encoding="utf-8"))

    def load_repo(self, repo_dir: Path) -> None:
        self.repo_dir = Path(repo_dir)
        self.base_sha = repo_sha(self.repo_dir)

    def reset(self) -> None:
        self.__init__(self.llm_responses, self.repo_dir)

    def snapshot(self) -> dict:
        return {"branches": sorted(self.branches), "commits": [{"branch": c["branch"], "message": c["commit_message"],
                                                                 "files": [a["file_path"] for a in c["actions"]]}
                                                                for c in self.commits],
                "merge_requests": [{k: m[k] for k in ("iid", "title", "source_branch", "target_branch", "web_url")}
                                   for m in self.mrs],
                "notes": [n["body"] for n in self.notes],
                "llm_calls": [c["schema"] for c in self.llm_calls], "unhandled": self.unhandled}


def paged(items: list, total: int | None = None) -> JSONResponse:
    return JSONResponse(items, headers={"x-total": str(total if total is not None else len(items)), "x-next-page": "",
                                        "x-page": "1", "x-per-page": "100", "x-total-pages": "1"})


def create_fake_app(state: FakeState, *, public_url: str) -> FastAPI:
    app = FastAPI(title="CodePilot E2E fakes")
    p42 = "/api/v4/projects/42"

    def main_branch() -> dict:
        b = fixture("branch_main.json")
        b["commit"] = {**b["commit"], "id": state.base_sha, "short_id": state.base_sha[:8]}
        return b

    # ------------------------------------------------------------------ OAuth
    @app.get("/oauth/authorize")
    async def authorize(redirect_uri: str, state: str) -> RedirectResponse:
        # A real GitLab would show its login + consent screens here.
        return RedirectResponse(f"{redirect_uri}?{urlencode({'code': 'e2e-auth-code', 'state': state})}", 302)

    @app.post("/oauth/token")
    async def token() -> dict:
        return fixture("oauth_token.json")

    # ------------------------------------------------------------------ read API
    @app.get("/api/v4/user")
    async def user() -> dict:
        return fixture("user.json")

    @app.get("/api/v4/projects")
    async def projects() -> JSONResponse:
        return paged(fixture("projects.json"))

    @app.get("/api/v4/projects/{pid}")
    async def project(pid: str) -> Response:
        name = {"42": "project_42.json", "43": "project_43.json"}.get(unquote(pid))
        return JSONResponse(fixture(name)) if name else JSONResponse({"message": "404 Project Not Found"}, 404)

    @app.get(p42 + "/repository/branches")
    async def branches() -> JSONResponse:
        others = [b for b in fixture("branches.json") if b["name"] != "main"]
        return paged([main_branch(), *others, *state.branches.values()])

    @app.get(p42 + "/repository/branches/{name:path}")
    async def branch(name: str) -> JSONResponse:
        name = unquote(name)
        if name == "main":
            return JSONResponse(main_branch())
        if name in state.branches:
            return JSONResponse(state.branches[name])
        return JSONResponse({"message": "404 Branch Not Found"}, 404)

    @app.get(p42 + "/protected_branches")
    async def protected() -> JSONResponse:
        return paged(fixture("protected_branches.json"))

    @app.get(p42 + "/repository/commits")
    async def commits() -> JSONResponse:
        return paged(fixture("commits.json"))

    @app.get(p42 + "/repository/tree")
    async def tree(request: Request) -> JSONResponse:
        root = request.query_params.get("path", "").strip("/")
        recursive = request.query_params.get("recursive") in ("true", "1")
        entries: dict[str, dict] = {}
        for f in repo_files(state.repo_dir):
            rel = f.relative_to(state.repo_dir).as_posix()
            if root and not rel.startswith(root + "/"):
                continue
            parts = rel[len(root) + 1:].split("/") if root else rel.split("/")
            prefix = f"{root}/" if root else ""
            for depth in range(len(parts) if recursive else 1):
                is_blob = depth == len(parts) - 1
                path = prefix + "/".join(parts[:depth + 1])
                entries.setdefault(path, {"id": hashlib.sha1(path.encode()).hexdigest(),  # noqa: S324
                                          "name": parts[depth], "type": "blob" if is_blob else "tree",
                                          "path": path, "mode": "100644" if is_blob else "040000"})
        return paged(list(entries.values()))

    def _repo_file(path: str) -> Path | None:
        target = (state.repo_dir / unquote(path)).resolve()
        return target if target.is_file() and state.repo_dir.resolve() in target.parents else None

    @app.get(p42 + "/repository/files/{path:path}/raw")
    async def file_raw(path: str) -> Response:
        f = _repo_file(path)
        return Response(f.read_bytes()) if f else JSONResponse({"message": "404 File Not Found"}, 404)

    @app.get(p42 + "/repository/files/{path:path}")
    async def file(path: str) -> Response:
        f = _repo_file(path)
        if f is None:
            return JSONResponse({"message": "404 File Not Found"}, 404)
        data = f.read_bytes()
        rel = f.relative_to(state.repo_dir.resolve()).as_posix()
        return JSONResponse({"file_name": f.name, "file_path": rel, "size": len(data), "encoding": "base64",
                             "content": base64.b64encode(data).decode(), "ref": "main", "blob_id": "b",
                             "commit_id": state.base_sha, "last_commit_id": state.base_sha})

    @app.get(p42 + "/repository/archive.tar.gz")
    async def archive() -> Response:
        return Response(repo_archive(state.repo_dir, state.base_sha), media_type="application/gzip")

    @app.get(p42 + "/issues")
    async def issues() -> JSONResponse:
        return paged(fixture("issues.json"))

    @app.get(p42 + "/issues/7")
    async def issue() -> dict:
        return fixture("issue_7.json")

    @app.get(p42 + "/issues/7/related_merge_requests")
    async def related() -> JSONResponse:
        return paged([])

    # ------------------------------------------------------------------ write API (stateful)
    @app.post(p42 + "/repository/branches")
    async def create_branch(request: Request) -> JSONResponse:
        params = dict(request.query_params)
        if not params:
            raw = (await request.body()).decode()
            params = json.loads(raw) if raw.lstrip().startswith("{") else dict(parse_qsl(raw))
        name = params["branch"]
        state.branches[name] = {"name": name, "protected": False, "default": False, "merged": False,
                                "commit": {"id": state.base_sha, "message": "base"}}
        return JSONResponse(state.branches[name], 201)

    @app.post(p42 + "/repository/commits")
    async def create_commit(request: Request) -> JSONResponse:
        body = await request.json()
        state.commits.append(body)
        sha = f"{len(state.commits):040x}"
        state.branches[body["branch"]]["commit"] = {"id": sha, "message": body["commit_message"]}
        return JSONResponse({**fixture("commit_created.json"), "id": sha, "message": body["commit_message"]}, 201)

    @app.get(p42 + "/merge_requests")
    async def list_mrs(request: Request) -> JSONResponse:
        src = request.query_params.get("source_branch")
        items = [m for m in state.mrs if src is None or m["source_branch"] == src]
        return paged(items if src else fixture("merge_requests.json") + items)

    @app.post(p42 + "/merge_requests")
    async def create_mr(request: Request) -> JSONResponse:
        body = await request.json()
        iid = 15 + len(state.mrs)
        mr = {**fixture("mr_created.json"), "title": body["title"], "description": body["description"],
              "source_branch": body["source_branch"], "target_branch": body["target_branch"], "iid": iid,
              "web_url": f"{public_url}/platform/billing-service/-/merge_requests/{iid}"}
        state.mrs.append(mr)
        return JSONResponse(mr, 201)

    @app.put(p42 + "/merge_requests/{iid}")
    async def update_mr(iid: int, request: Request) -> JSONResponse:
        mr = next(m for m in state.mrs if m["iid"] == iid)
        mr.update({k: v for k, v in (await request.json()).items() if k in ("description", "title")})
        return JSONResponse(mr)

    @app.get(p42 + "/issues/7/notes")
    async def notes() -> JSONResponse:
        return paged(fixture("issue_7_notes.json") + state.notes)

    @app.post(p42 + "/issues/7/notes")
    async def create_note(request: Request) -> JSONResponse:
        note = {**fixture("issue_note_created.json"), "body": (await request.json())["body"]}
        state.notes.append(note)
        return JSONResponse(note, 201)

    # ------------------------------------------------------------------ OpenAI-compatible LLM
    @app.get("/v1/models")
    async def models() -> dict:
        return {"object": "list", "data": [{"id": "e2e-coder", "object": "model", "owned_by": "e2e"}]}

    @app.post("/v1/chat/completions")
    async def chat(request: Request) -> JSONResponse:
        body = await request.json()
        fmt = body.get("response_format") or {}
        schema = (fmt.get("json_schema") or {}).get("name", "text")
        state.llm_calls.append({"schema": schema, "model": body.get("model")})
        payload = state.llm_responses.get(schema)
        content = json.dumps(payload) if payload is not None else "OK"
        return JSONResponse({"id": f"chatcmpl-{len(state.llm_calls)}", "object": "chat.completion", "created": 0,
                             "model": body.get("model", "e2e-coder"),
                             "choices": [{"index": 0, "finish_reason": "stop",
                                          "message": {"role": "assistant", "content": content}}],
                             "usage": {"prompt_tokens": 120, "completion_tokens": 40, "total_tokens": 160}})

    # ------------------------------------------------------------------ test hooks
    @app.get("/_state")
    async def get_state() -> dict:
        return state.snapshot()

    @app.post("/_reset")
    async def reset() -> dict:
        state.reset()
        return {"ok": True}

    @app.api_route("/{path:path}", methods=["GET", "POST", "PUT", "DELETE", "PATCH"])
    async def unhandled(path: str, request: Request) -> JSONResponse:
        state.unhandled.append(f"{request.method} /{path}")
        return JSONResponse({"message": "404 Not Found (not implemented by the E2E fake)"}, 404)

    return app
