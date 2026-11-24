"""Persistent repository index: indexing, incremental updates, hybrid search, API, agent context verification."""

import hashlib
import io
import math
import re
import tarfile
import uuid
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from sqlalchemy import func, select, update

from app.database.models import (
    AIProvider,
    ModelProfile,
    Organization,
    RepositoryChunk,
    RepositoryFile,
    RepositoryIndex,
)
from app.modules.repository_intelligence.indexer import RepositoryIndexer
from app.modules.repository_intelligence.settings import IndexingSettings, save_indexing_settings
from app.modules.repository_intelligence.vector_store import VectorStore, collection_name
from tests.conftest import FIXTURES, GITLAB_API

EMB_BASE = "http://embeddings.test/v1"
DIM = 64
SHA1 = "a1b2c3d4e5f60718293a4b5c6d7e8f9012345678"
SHA2 = "b2c3d4e5f60718293a4b5c6d7e8f901234567890"


def fake_embedding(text: str) -> list[float]:
    """Deterministic bag-of-words embedding: texts sharing words get similar vectors."""
    vec = [0.0] * DIM
    for w in re.findall(r"[a-z]+", text.lower()):
        vec[int(hashlib.md5(w.encode()).hexdigest(), 16) % DIM] += 1.0  # noqa: S324 - test only
    norm = math.sqrt(sum(v * v for v in vec)) or 1.0
    return [v / norm for v in vec]


def embeddings_handler(request: httpx.Request) -> httpx.Response:
    import json

    texts = json.loads(request.content)["input"]
    return httpx.Response(200, json={"object": "list", "model": "bge-code", "usage": {"prompt_tokens": len(texts)},
                                     "data": [{"object": "embedding", "index": i, "embedding": fake_embedding(t)}
                                              for i, t in enumerate(texts)]})


def archive(files: dict[str, str], sha: str) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for path, content in files.items():
            data = content.encode()
            info = tarfile.TarInfo(f"billing-service-{sha}-{sha}/{path}")
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    return buf.getvalue()


def repo_files() -> dict[str, str]:
    src = FIXTURES / "repos" / "billing-service"
    return {p.relative_to(src).as_posix(): p.read_text(encoding="utf-8", errors="ignore")
            for p in src.rglob("*") if p.is_file() and "__pycache__" not in p.parts}


def set_head(gitlab_mock, sha: str, files: dict[str, str]):
    gitlab_mock.get(f"{GITLAB_API}/projects/42/repository/branches/main").mock(return_value=httpx.Response(
        200, json={"name": "main", "default": True, "protected": True, "commit": {"id": sha, "short_id": sha[:8]}}))
    return gitlab_mock.get(f"{GITLAB_API}/projects/42/repository/archive.tar.gz").mock(
        return_value=httpx.Response(200, content=archive(files, sha)))


async def configure_embeddings(session_factory, *, enabled: bool = True) -> uuid.UUID | None:
    async with session_factory() as db:
        org = (await db.execute(select(Organization))).scalar_one()
        profile_id = None
        if enabled:
            provider = AIProvider(organization_id=org.id, name="Embeddings", base_url=EMB_BASE, timeout_seconds=30)
            db.add(provider)
            await db.flush()
            profile = ModelProfile(organization_id=org.id, provider_id=provider.id, name="Code embeddings",
                                   model_identifier="bge-code", context_window=8192)
            db.add(profile)
            await db.flush()
            profile_id = profile.id
        await save_indexing_settings(db, org.id, IndexingSettings(embedding_model_profile_id=profile_id))
        await db.commit()
        return profile_id


@pytest.fixture
async def project_id(authed):
    resp = await authed.get("/api/v1/gitlab/projects/42")
    assert resp.status_code == 200, resp.text
    return resp.json()["id"]


@pytest.fixture
def embeddings(gitlab_mock):
    return gitlab_mock.post(f"{EMB_BASE}/embeddings").mock(side_effect=embeddings_handler)


async def index(client, session_factory, project_id, **body) -> dict:
    resp = await client.post(f"/api/v1/projects/{project_id}/index", json=body)
    assert resp.status_code == 202, resp.text
    run_id = resp.json()["id"]
    assert ("index", run_id, None) in client._transport.app.state.dispatcher.calls  # noqa: SLF001
    await RepositoryIndexer(session_factory).run(run_id)
    async with session_factory() as db:
        return (await db.get(RepositoryIndex, uuid.UUID(run_id))).__dict__


async def search(client, project_id, query, mode="hybrid", **extra):
    resp = await client.post(f"/api/v1/projects/{project_id}/search", json={"query": query, "mode": mode, **extra})
    assert resp.status_code == 200, resp.text
    return resp.json()


async def test_search_requires_an_index(authed, project_id):
    resp = await authed.post(f"/api/v1/projects/{project_id}/search", json={"query": "discount"})
    assert resp.status_code == 409 and resp.json()["error"]["code"] == "index_not_ready"
    status = (await authed.get(f"/api/v1/projects/{project_id}/index/status")).json()
    assert status["available"] is True and status["indexed"] is None and status["branch"] == "main"
    assert status["semantic"]["enabled"] is False and "No embedding model" in status["semantic"]["reason"]


async def test_full_index_search_and_lookups(authed, gitlab_mock, session_factory, project_id, embeddings):
    await configure_embeddings(session_factory)
    set_head(gitlab_mock, SHA1, repo_files())
    run = await index(authed, session_factory, project_id)
    assert run["status"] == "completed", run["error"]
    assert run["commit_sha"] == SHA1 and run["embedding_model"] == "Code embeddings (bge-code)"
    assert run["stats"]["status"] == "ready" and run["stats"]["chunks_embedded"] == run["chunk_count"] > 0

    async with session_factory() as db:
        files = {f.path: f for f in (await db.execute(select(RepositoryFile))).scalars()}
    # exclusions: .gitignore'd node_modules, sensitive .env
    assert "billing/api.py" in files and not any(p.startswith(("node_modules", ".env")) for p in files)
    assert files["billing/api.py"].role == "api" and files["tests/test_discounts.py"].role == "test"
    assert files["billing/api.py"].facts["endpoints"][0]["path"] == "/invoices/{invoice_id}/discount"

    # vectors carry the spec metadata and are tenant/project scoped
    points, _ = await VectorStore().client.scroll(collection_name(DIM), limit=1, with_payload=True,
                                                  scroll_filter=None)
    payload = points[0].payload
    assert {"project_id", "repository_id", "branch", "file_path", "language", "symbol_name", "chunk_type",
            "commit_sha", "content_hash", "visibility", "organization_id"} <= set(payload)

    hybrid = await search(authed, project_id, "apply discount to invoice total")
    assert hybrid["commit_sha"] == SHA1 and hybrid["semantic_enabled"] is True
    assert "billing/discounts.py" in [h["path"] for h in hybrid["items"][:3]]
    assert "keyword" in hybrid["items"][0]["sources"]
    assert any("semantic" in h["sources"] for h in hybrid["items"])

    semantic = await search(authed, project_id, "apply discount", mode="semantic")
    assert semantic["items"] and semantic["items"][0]["sources"] == ["semantic"]

    exact = await search(authed, project_id, "percent / 100", mode="exact")
    assert [(h["path"], h["start_line"]) for h in exact["items"]] == [("billing/discounts.py", 2)]
    assert exact["items"][0]["snippet_start_line"] == 1 and "percent / 100" in exact["items"][0]["snippet"]

    sym = await search(authed, project_id, "apply_discount", mode="symbol")
    assert sym["items"][0]["symbol_name"] == "apply_discount" and sym["items"][0]["path"] == "billing/discounts.py"

    files_hit = await search(authed, project_id, "test_", mode="file")
    assert [h["path"] for h in files_hit["items"]] == ["tests/test_discounts.py"]

    symbols = (await authed.get(f"/api/v1/projects/{project_id}/symbols", params={"q": "discount"})).json()
    assert {s["name"] for s in symbols["items"]} >= {"apply_discount", "discount_invoice"}

    deps = (await authed.get(f"/api/v1/projects/{project_id}/dependencies",
                             params={"path": "billing/discounts.py"})).json()
    assert deps["imported_by"] == ["billing/api.py", "tests/test_discounts.py"]
    api_deps = (await authed.get(f"/api/v1/projects/{project_id}/dependencies",
                                 params={"path": "billing/api.py"})).json()
    assert api_deps["imports"] == [{"module": "billing.discounts", "path": "billing/discounts.py"}]
    assert api_deps["external"] == ["fastapi"]

    summary = (await authed.get(f"/api/v1/projects/{project_id}/repository-summary")).json()
    s = summary["index"]["summary"]
    assert summary["available"] and "FastAPI" in s["frameworks"] and s["api_endpoints"]["count"] == 1
    assert s["languages"][0]["language"] == "python" and s["test_files"] == 1

    status = (await authed.get(f"/api/v1/projects/{project_id}/index/status")).json()
    assert status["indexed"]["commit_sha"] == SHA1 and status["current"] is None
    assert status["semantic"] == {"enabled": True, "model": "Code embeddings (bge-code)", "reason": None}


async def test_incremental_updates(authed, gitlab_mock, session_factory, project_id, embeddings):
    await configure_embeddings(session_factory)
    files = repo_files()
    archive_route = set_head(gitlab_mock, SHA1, files)
    first = await index(authed, session_factory, project_id)
    embedded_first = embeddings.call_count

    # same commit -> up to date, nothing downloaded or embedded
    again = await index(authed, session_factory, project_id)
    assert again["status"] == "up_to_date" and again["file_count"] == first["file_count"]
    assert archive_route.call_count == 1 and embeddings.call_count == embedded_first

    # new commit: one file changed, one added, one removed
    files2 = dict(files)
    files2["billing/discounts.py"] = "def apply_discount(total, percent):\n    return round(total * (1 - percent / 100), 2)\n"
    files2["billing/refunds.py"] = "from billing.discounts import apply_discount\n\n\ndef refund(total):\n    return -total\n"
    del files2["README.md"]
    set_head(gitlab_mock, SHA2, files2)
    third = await index(authed, session_factory, project_id)
    st = third["stats"]
    assert third["status"] == "completed" and third["previous_commit_sha"] == SHA1
    assert (st["files_changed"], st["files_added"], st["files_removed"]) == (1, 1, 1)
    assert st["files_unchanged"] == first["file_count"] - 2
    assert 0 < st["chunks_embedded"] < first["chunk_count"]  # only changed/new chunks were embedded

    async with session_factory() as db:
        paths = set((await db.execute(select(RepositoryFile.path))).scalars())
        commits = set((await db.execute(select(RepositoryFile.indexed_commit))).scalars())
        chunk_ids = set((await db.execute(select(RepositoryChunk.id))).scalars())
    assert "README.md" not in paths and "billing/refunds.py" in paths and commits == {SHA2}
    # Qdrant only holds vectors of current chunks (stale ones deleted)
    points, _ = await VectorStore().client.scroll(collection_name(DIM), limit=1000, with_payload=["project_id"])
    ours = {uuid.UUID(str(p.id)) for p in points if p.payload["project_id"] == project_id}
    assert ours == chunk_ids

    exact = await search(authed, project_id, "round(total", mode="exact")
    assert exact["commit_sha"] == SHA2 and exact["items"][0]["path"] == "billing/discounts.py"
    deps = (await authed.get(f"/api/v1/projects/{project_id}/dependencies",
                             params={"path": "billing/discounts.py"})).json()
    assert "billing/refunds.py" in deps["imported_by"]

    history = (await authed.get(f"/api/v1/projects/{project_id}/index/history")).json()["items"]
    assert [h["status"] for h in history] == ["completed", "up_to_date", "completed"]
    assert history[0]["triggered_by"] == "jdoe"

    # full rebuild re-embeds everything
    full = await index(authed, session_factory, project_id, full=True)
    assert full["mode"] == "full" and full["stats"]["chunks_embedded"] == full["chunk_count"]


async def test_index_without_embeddings_and_embedding_failures(authed, gitlab_mock, session_factory, project_id):
    await configure_embeddings(session_factory, enabled=False)
    set_head(gitlab_mock, SHA1, repo_files())
    run = await index(authed, session_factory, project_id)
    assert run["status"] == "completed" and run["stats"]["status"] == "disabled" and run["embedding_model"] is None
    hybrid = await search(authed, project_id, "apply discount")
    assert hybrid["semantic_enabled"] is False and hybrid["items"]
    assert all(h["sources"] != ["semantic"] for h in hybrid["items"])
    resp = await authed.post(f"/api/v1/projects/{project_id}/search", json={"query": "x", "mode": "semantic"})
    assert resp.status_code == 409 and resp.json()["error"]["code"] == "semantic_unavailable"

    # embedding endpoint down: the index still completes, keyword search keeps working
    await configure_embeddings(session_factory)
    gitlab_mock.post(f"{EMB_BASE}/embeddings").mock(return_value=httpx.Response(503, json={"error": "down"}))
    from app.modules.ai_providers.openai_compatible import reset_circuit_breakers

    reset_circuit_breakers()
    broken = await index(authed, session_factory, project_id)
    reset_circuit_breakers()
    assert broken["status"] == "completed" and broken["stats"]["status"] == "failed"
    assert "HTTP 503" in broken["stats"]["reason"] or "failed" in broken["stats"]["reason"]
    assert (await search(authed, project_id, "discount", mode="keyword"))["items"]


async def test_concurrent_runs_and_failures(authed, gitlab_mock, session_factory, project_id):
    await configure_embeddings(session_factory, enabled=False)
    first = await authed.post(f"/api/v1/projects/{project_id}/index", json={})
    assert first.status_code == 202
    second = await authed.post(f"/api/v1/projects/{project_id}/index", json={})
    assert second.status_code == 409 and second.json()["error"]["code"] == "index_in_progress"
    status = (await authed.get(f"/api/v1/projects/{project_id}/index/status")).json()
    assert status["current"]["status"] == "pending"

    gitlab_mock.get(f"{GITLAB_API}/projects/42/repository/branches/nope").mock(
        return_value=httpx.Response(404, json={"message": "404 Branch Not Found"}))
    run_id = (await authed.post(f"/api/v1/projects/{project_id}/index", json={"branch": "nope"})).json()["id"]
    assert await RepositoryIndexer(session_factory).run(run_id) == "failed"
    async with session_factory() as db:
        row = await db.get(RepositoryIndex, uuid.UUID(run_id))
    assert "nope" in row.error

    # a run that stopped making progress no longer blocks new runs
    async with session_factory() as db:
        await db.execute(update(RepositoryIndex).where(RepositoryIndex.id == uuid.UUID(first.json()["id"]))
                         .values(updated_at=datetime.now(UTC) - timedelta(hours=1)))
        await db.commit()
    assert (await authed.post(f"/api/v1/projects/{project_id}/index", json={})).status_code == 202


async def test_admin_indexing_settings(authed, session_factory):
    current = (await authed.get("/api/v1/admin/indexing")).json()
    assert current["enabled"] is True and current["embedding_model_profile_id"] is None
    bad = await authed.put("/api/v1/admin/indexing", json={**current, "embedding_model_profile_id": str(uuid.uuid4())})
    assert bad.status_code == 422
    profile_id = await configure_embeddings(session_factory)
    ok = await authed.put("/api/v1/admin/indexing", json={
        **current, "embedding_model_profile_id": str(profile_id), "auto_refresh_minutes": 60,
        "exclude_patterns": ["docs/", "  ", "*.generated.ts"]})
    assert ok.status_code == 200
    assert ok.json()["exclude_patterns"] == ["docs/", "*.generated.ts"] and ok.json()["auto_refresh_minutes"] == 60
    assert (await authed.put("/api/v1/admin/indexing", json={**current, "chunk_max_lines": 1})).status_code == 422


async def test_exclude_patterns_and_disabled_indexing(authed, gitlab_mock, session_factory, project_id):
    async with session_factory() as db:
        org = (await db.execute(select(Organization))).scalar_one()
        await save_indexing_settings(db, org.id, IndexingSettings(exclude_patterns=["tests/"]))
        await db.commit()
    set_head(gitlab_mock, SHA1, repo_files())
    await index(authed, session_factory, project_id)
    async with session_factory() as db:
        assert not (await db.execute(select(func.count()).select_from(RepositoryFile).where(
            RepositoryFile.path.like("tests/%")))).scalar_one()
        await save_indexing_settings(db, org.id, IndexingSettings(enabled=False))
        await db.commit()
    resp = await authed.post(f"/api/v1/projects/{project_id}/index", json={})
    assert resp.status_code == 409 and resp.json()["error"]["code"] == "indexing_disabled"


async def test_agent_context_uses_index_and_verifies_against_workspace(authed, gitlab_mock, session_factory,
                                                                     project_id, embeddings):
    from app.modules.repository_intelligence.context_builder import build_context
    from app.modules.repository_intelligence.search import index_candidates
    from app.modules.repository_intelligence.workspace import Workspace

    await configure_embeddings(session_factory)
    files = repo_files()
    set_head(gitlab_mock, SHA1, files)
    await index(authed, session_factory, project_id)

    # The task workspace is at a newer commit: discounts.py changed, api.py deleted.
    work = dict(files)
    work["billing/discounts.py"] = "def apply_discount(total, percent):\n    return max(0, total - percent)\n"
    del work["billing/api.py"]
    ws = Workspace(f"ctx-{uuid.uuid4()}")
    ws.extract_archive(archive(work, SHA2))

    async with session_factory() as db:
        org = (await db.execute(select(Organization))).scalar_one()
        cands = await index_candidates(db, org_id=org.id, project_id=uuid.UUID(project_id), branch="main",
                                       query_texts=["discount invoice endpoint"])
    assert {"billing/discounts.py", "billing/api.py"} <= {c.path for c in cands}
    ctx = build_context(ws, query_texts=["unrelated words"], index_candidates=cands, token_budget=4000)
    by_path = {c.path: c for c in ctx}
    assert "billing/api.py" not in by_path  # deleted in the workspace -> never sent to the model
    disc = by_path["billing/discounts.py"]
    assert "max(0, total - percent)" in disc.content  # current workspace content, not the indexed one
    assert "changed since indexing" in disc.reason and disc.reason.startswith("repository index")

    # unindexed branch -> no candidates, agents fall back to workspace scanning
    async with session_factory() as db:
        assert await index_candidates(db, org_id=org.id, project_id=uuid.UUID(project_id), branch="develop",
                                      query_texts=["discount"]) == []


async def test_auto_refresh_enqueues_runs_as_last_user(authed, gitlab_mock, session_factory, project_id):
    from app.workers.maintenance_worker import enqueue_index_refreshes

    await configure_embeddings(session_factory, enabled=False)
    set_head(gitlab_mock, SHA1, repo_files())
    await index(authed, session_factory, project_id)
    assert await enqueue_index_refreshes(session_factory) == []  # auto refresh off

    async with session_factory() as db:
        org = (await db.execute(select(Organization))).scalar_one()
        await save_indexing_settings(db, org.id, IndexingSettings(auto_refresh_minutes=30))
        await db.commit()
    assert await enqueue_index_refreshes(session_factory) == []  # not due yet
    async with session_factory() as db:
        await db.execute(update(RepositoryIndex).values(created_at=datetime.now(UTC) - timedelta(hours=1)))
        await db.commit()
    created = await enqueue_index_refreshes(session_factory)
    assert len(created) == 1
    async with session_factory() as db:
        run = await db.get(RepositoryIndex, uuid.UUID(created[0]))
        first = (await db.execute(select(RepositoryIndex).where(RepositoryIndex.trigger == "manual"))).scalar_one()
    assert run.trigger == "auto" and run.triggered_by_id == first.triggered_by_id and run.mode == "incremental"
    assert await RepositoryIndexer(session_factory).run(created[0]) == "up_to_date"
