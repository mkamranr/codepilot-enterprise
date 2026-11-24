"""Qdrant vector store for code chunks (spec §9.3).

One collection per embedding dimension (``codepilot_code_<dim>``). Every point carries the spec's metadata and is
always queried with organization + project + branch filters, so retrieval never crosses tenants or projects.
Point ids are the ``repository_chunks.id`` values.

``QDRANT_URL=:memory:`` (tests / local dev) uses qdrant-client's embedded mode, shared per process.
"""

import uuid
from dataclasses import dataclass

from qdrant_client import AsyncQdrantClient, models

from app.config import get_settings

_client: AsyncQdrantClient | None = None
_known_collections: set[str] = set()


def get_qdrant() -> AsyncQdrantClient:
    global _client
    if _client is None:
        url = get_settings().qdrant_url
        if url == ":memory:":
            _client = AsyncQdrantClient(location=":memory:")
        else:
            _client = AsyncQdrantClient(url=url, timeout=30)
    return _client


def reset_qdrant() -> None:
    """Tests: forget the shared client."""
    global _client
    _client = None
    _known_collections.clear()


def collection_name(dim: int) -> str:
    return f"codepilot_code_{dim}"


@dataclass
class VectorHit:
    chunk_id: uuid.UUID
    score: float


def _scope(org_id: uuid.UUID, project_id: uuid.UUID, branch: str) -> models.Filter:
    return models.Filter(must=[
        models.FieldCondition(key="organization_id", match=models.MatchValue(value=str(org_id))),
        models.FieldCondition(key="project_id", match=models.MatchValue(value=str(project_id))),
        models.FieldCondition(key="branch", match=models.MatchValue(value=branch)),
    ])


class VectorStore:
    def __init__(self, client: AsyncQdrantClient | None = None) -> None:
        self.client = client or get_qdrant()

    async def ensure_collection(self, dim: int) -> str:
        name = collection_name(dim)
        if name in _known_collections:
            return name
        if not await self.client.collection_exists(name):
            await self.client.create_collection(
                name, vectors_config=models.VectorParams(size=dim, distance=models.Distance.COSINE))
            for key in ("organization_id", "project_id", "branch", "file_path"):
                await self.client.create_payload_index(name, key, field_schema=models.PayloadSchemaType.KEYWORD)
        _known_collections.add(name)
        return name

    async def upsert(self, dim: int, points: list[tuple[uuid.UUID, list[float], dict]]) -> None:
        if not points:
            return
        name = await self.ensure_collection(dim)
        await self.client.upsert(name, points=[models.PointStruct(id=str(pid), vector=vec, payload=payload)
                                               for pid, vec, payload in points], wait=True)

    async def delete(self, ids: list[uuid.UUID]) -> None:
        if not ids:
            return
        for name in await self._collections():
            await self.client.delete(name, points_selector=models.PointIdsList(points=[str(i) for i in ids]),
                                     wait=True)

    async def delete_scope(self, org_id: uuid.UUID, project_id: uuid.UUID, branch: str) -> None:
        for name in await self._collections():
            await self.client.delete(name, points_selector=models.FilterSelector(
                filter=_scope(org_id, project_id, branch)), wait=True)

    async def search(self, vector: list[float], *, org_id: uuid.UUID, project_id: uuid.UUID, branch: str,
                     limit: int = 20, language: str | None = None, path_prefix: str | None = None) -> list[VectorHit]:
        name = collection_name(len(vector))
        if not await self.client.collection_exists(name):
            return []
        flt = _scope(org_id, project_id, branch)
        if language:
            flt.must.append(models.FieldCondition(key="language", match=models.MatchValue(value=language)))
        res = await self.client.query_points(name, query=vector, query_filter=flt, limit=limit * 3 if path_prefix
                                             else limit, with_payload=["file_path"])
        hits = [VectorHit(uuid.UUID(str(p.id)), float(p.score)) for p in res.points
                if not path_prefix or str((p.payload or {}).get("file_path", "")).startswith(path_prefix)]
        return hits[:limit]

    async def _collections(self) -> list[str]:
        resp = await self.client.get_collections()
        return [c.name for c in resp.collections if c.name.startswith("codepilot_code_")]
