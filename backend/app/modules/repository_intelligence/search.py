"""Hybrid repository retrieval (spec §9.3): semantic (Qdrant), keyword (Postgres full-text), exact substring,
symbol, file and dependency lookup - always scoped to one project and branch.

Hybrid ranking fuses the keyword and semantic result lists with Reciprocal Rank Fusion and boosts chunks whose
symbol matches the query. Without an embedding model, hybrid degrades to keyword + symbol.
"""

import re
import uuid
from dataclasses import asdict, dataclass, field

from sqlalchemy import and_, func, literal_column, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import RepositoryChunk, RepositoryDependency, RepositoryFile, RepositorySymbol
from app.modules.ai_providers.openai_compatible import OpenAICompatibleClient
from app.modules.repository_intelligence.chunker import split_identifier
from app.modules.repository_intelligence.context_builder import terms_from
from app.modules.repository_intelligence.settings import get_indexing_settings, resolve_embedding
from app.modules.repository_intelligence.vector_store import VectorStore

MODES = ("hybrid", "semantic", "keyword", "exact", "symbol", "file")
RRF_K = 60
_TERM = re.compile(r"^[a-z0-9_]+$")


@dataclass
class SearchHit:
    path: str
    start_line: int
    end_line: int
    language: str | None
    chunk_type: str | None
    symbol_name: str | None
    snippet: str
    score: float
    sources: list[str] = field(default_factory=list)
    kind: str = "chunk"  # chunk|symbol|file
    snippet_start_line: int = 0  # line number of the snippet's first line

    def as_dict(self) -> dict:
        return asdict(self)


def _like(q: str) -> str:
    return "%" + q.replace("\\", "\\\\").replace("%", r"\%").replace("_", r"\_") + "%"


def _snippet(content: str, query: str, max_lines: int = 14) -> tuple[str, int]:
    """(snippet, offset of its first line in ``content``), centred on the first line matching the whole query,
    else any of its words."""
    lines = content.splitlines()
    ql = query.lower().strip()
    words = re.findall(r"[a-z0-9_]{3,}", ql)
    at = next((i for i, ln in enumerate(lines) if ql and ql in ln.lower()), None)
    if at is None:
        at = next((i for i, ln in enumerate(lines) if any(w in ln.lower() for w in words)), 0)
    start = max(0, at - 3)
    return "\n".join(lines[start:start + max_lines]), start


class RepositorySearch:
    def __init__(self, db: AsyncSession, vectors: VectorStore | None = None) -> None:
        self.db = db
        self.vectors = vectors or VectorStore()

    def _scope(self, model, project_id: uuid.UUID, branch: str, language: str | None = None,
               path_prefix: str | None = None):
        conds = [model.project_id == project_id, model.branch == branch]
        if language and hasattr(model, "language"):
            conds.append(model.language == language)
        if path_prefix:
            conds.append(model.path.like(path_prefix.replace("%", r"\%") + "%"))
        return and_(*conds)

    async def semantic_status(self, org_id: uuid.UUID) -> tuple[bool, str | None, str | None]:
        settings = await get_indexing_settings(self.db, org_id)
        runtime, reason = await resolve_embedding(self.db, settings)
        return runtime is not None, runtime.label if runtime else None, reason

    # ------------------------------------------------------------------ individual retrievers
    async def keyword(self, project_id, branch, query: str, limit: int, **f) -> list[SearchHit]:
        words: list[str] = []
        for t in terms_from(query)[:20]:
            words += [t, *split_identifier(t)]
        words = [w for w in dict.fromkeys(words) if _TERM.match(w)]
        if not words:
            return []
        tsq = func.to_tsquery("simple", " | ".join(words))
        rank = func.ts_rank_cd(RepositoryChunk.search_vector, tsq).label("rank")
        rows = (await self.db.execute(
            select(RepositoryChunk, rank).where(self._scope(RepositoryChunk, project_id, branch, **f),
                                                RepositoryChunk.search_vector.op("@@")(tsq))
            .order_by(literal_column("rank").desc()).limit(limit))).all()
        return [self._hit(c, float(r), "keyword", query) for c, r in rows]

    async def exact(self, project_id, branch, query: str, limit: int, **f) -> list[SearchHit]:
        if not query.strip():
            return []
        rows = (await self.db.execute(
            select(RepositoryChunk).where(self._scope(RepositoryChunk, project_id, branch, **f),
                                          RepositoryChunk.content.ilike(_like(query)))
            .order_by(RepositoryChunk.path, RepositoryChunk.chunk_index).limit(limit))).scalars().all()
        out = []
        for c in rows:
            line = next((c.start_line + i for i, ln in enumerate(c.content.splitlines())
                         if query.lower() in ln.lower()), c.start_line)
            hit = self._hit(c, 1.0, "exact", query)
            hit.start_line = hit.end_line = line
            out.append(hit)
        return out

    async def semantic(self, org_id, project_id, branch, query: str, limit: int, **f) -> list[SearchHit]:
        settings = await get_indexing_settings(self.db, org_id)
        runtime, _ = await resolve_embedding(self.db, settings)
        if runtime is None or not query.strip():
            return []
        async with OpenAICompatibleClient(runtime.provider) as client:
            (vector,), _ = await client.embed(runtime.model, [query[:4000]])
        hits = await self.vectors.search(vector, org_id=org_id, project_id=project_id, branch=branch, limit=limit,
                                         language=f.get("language"), path_prefix=f.get("path_prefix"))
        if not hits:
            return []
        chunks = {c.id: c for c in (await self.db.execute(select(RepositoryChunk).where(
            RepositoryChunk.id.in_([h.chunk_id for h in hits]),
            self._scope(RepositoryChunk, project_id, branch)))).scalars()}
        # Vectors whose chunk no longer exists (file changed since) are dropped here.
        return [self._hit(chunks[h.chunk_id], h.score, "semantic", query) for h in hits if h.chunk_id in chunks]

    async def symbols(self, project_id, branch, query: str, limit: int, kind: str | None = None,
                      path_prefix: str | None = None, **_) -> list[SearchHit]:
        q = query.strip()
        conds = [self._scope(RepositorySymbol, project_id, branch, path_prefix=path_prefix)]
        if q:
            conds.append(RepositorySymbol.name.ilike(_like(q)))
        if kind:
            conds.append(RepositorySymbol.kind == kind)
        not_exact = func.lower(RepositorySymbol.name) != q.lower()  # exact matches (False) sort first
        rows = (await self.db.execute(
            select(RepositorySymbol).where(*conds)
            .order_by(not_exact, func.length(RepositorySymbol.name), RepositorySymbol.path)
            .limit(limit))).scalars().all()
        return [SearchHit(path=s.path, start_line=s.line, end_line=s.end_line, language=None, chunk_type=s.kind,
                          symbol_name=f"{s.parent}.{s.name}" if s.parent else s.name,
                          snippet=f"{s.kind} {s.parent + '.' if s.parent else ''}{s.name}",
                          score=1.0 if s.name.lower() == q.lower() else 0.5, sources=["symbol"], kind="symbol")
                for s in rows]

    async def files(self, project_id, branch, query: str, limit: int, language: str | None = None,
                    path_prefix: str | None = None, **_) -> list[SearchHit]:
        conds = [self._scope(RepositoryFile, project_id, branch, language, path_prefix)]
        if query.strip():
            conds.append(RepositoryFile.path.ilike(_like(query.strip())))
        rows = (await self.db.execute(select(RepositoryFile).where(*conds)
                                      .order_by(func.length(RepositoryFile.path)).limit(limit))).scalars().all()
        return [SearchHit(path=r.path, start_line=1, end_line=r.line_count, language=r.language, chunk_type=r.role,
                          symbol_name=None, snippet=f"{r.role} · {r.line_count} lines · {r.size} bytes", score=1.0,
                          sources=["file"], kind="file") for r in rows]

    # ------------------------------------------------------------------ hybrid
    async def search(self, org_id, project_id, branch, query: str, *, mode: str = "hybrid", limit: int = 20,
                     language: str | None = None, path_prefix: str | None = None, kind: str | None = None
                     ) -> list[SearchHit]:
        f = {"language": language, "path_prefix": path_prefix}
        if mode == "keyword":
            return await self.keyword(project_id, branch, query, limit, **f)
        if mode == "exact":
            return await self.exact(project_id, branch, query, limit, **f)
        if mode == "semantic":
            return await self.semantic(org_id, project_id, branch, query, limit, **f)
        if mode == "symbol":
            return await self.symbols(project_id, branch, query, limit, kind=kind, path_prefix=path_prefix)
        if mode == "file":
            return await self.files(project_id, branch, query, limit, **f)
        keyword = await self.keyword(project_id, branch, query, limit * 2, **f)
        semantic = await self.semantic(org_id, project_id, branch, query, limit * 2, **f)
        symbol_names = {h.symbol_name.split(".")[-1].lower() for h in
                        await self.symbols(project_id, branch, query.strip().split()[0] if query.strip() else "",
                                           20, path_prefix=path_prefix) if h.symbol_name} if query.strip() else set()
        fused: dict[tuple[str, int], SearchHit] = {}
        for results in (keyword, semantic):
            for rank, hit in enumerate(results):
                key = (hit.path, hit.start_line)
                cur = fused.get(key)
                score = 1.0 / (RRF_K + rank + 1)
                if cur is None:
                    hit.score = score
                    fused[key] = hit
                else:
                    cur.score += score
                    cur.sources = sorted(set(cur.sources) | set(hit.sources))
        for hit in fused.values():
            if hit.symbol_name and hit.symbol_name.split(".")[-1].lower() in symbol_names:
                hit.score += 1.0 / RRF_K
                hit.sources = sorted(set(hit.sources) | {"symbol"})
        return sorted(fused.values(), key=lambda h: -h.score)[:limit]

    # ------------------------------------------------------------------ dependency lookup
    async def dependencies(self, project_id, branch, path: str) -> dict:
        imports = (await self.db.execute(select(RepositoryDependency).where(
            self._scope(RepositoryDependency, project_id, branch), RepositoryDependency.source_path == path)
            .order_by(RepositoryDependency.external, RepositoryDependency.module))).scalars().all()
        imported_by = (await self.db.execute(select(RepositoryDependency.source_path).where(
            self._scope(RepositoryDependency, project_id, branch), RepositoryDependency.target_path == path)
            .distinct().order_by(RepositoryDependency.source_path))).scalars().all()
        return {"path": path,
                "imports": [{"module": d.module, "path": d.target_path} for d in imports if not d.external],
                "external": sorted({d.module for d in imports if d.external}),
                "imported_by": list(imported_by)}

    async def related_files(self, project_id, branch, paths: list[str], limit: int = 20) -> list[str]:
        """Files connected to ``paths`` through imports in either direction (for context building)."""
        if not paths:
            return []
        rows = (await self.db.execute(select(RepositoryDependency.source_path, RepositoryDependency.target_path)
                                      .where(self._scope(RepositoryDependency, project_id, branch),
                                             RepositoryDependency.external.is_(False),
                                             or_(RepositoryDependency.source_path.in_(paths),
                                                 RepositoryDependency.target_path.in_(paths))))).all()
        out = []
        for src, tgt in rows:
            for p in (src, tgt):
                if p and p not in paths and p not in out:
                    out.append(p)
        return out[:limit]

    def _hit(self, c: RepositoryChunk, score: float, source: str, query: str) -> SearchHit:
        snippet, offset = _snippet(c.content, query)
        return SearchHit(path=c.path, start_line=c.start_line, end_line=c.end_line, language=c.language,
                         chunk_type=c.chunk_type, symbol_name=c.symbol_name, snippet=snippet,
                         score=score, sources=[source], snippet_start_line=c.start_line + offset)


async def index_candidates(db: AsyncSession, *, org_id: uuid.UUID, project_id: uuid.UUID, branch: str,
                           query_texts: list[str], seed_paths: list[str] | None = None,
                           limit: int = 12) -> list:
    """Ranked file candidates for agent context from the persistent index (empty when the branch isn't indexed).

    Hybrid search hits come first, then import neighbours of the seed paths / top hits. Each candidate carries the
    indexed content hash so the context builder can verify it against the task workspace.
    """
    from app.modules.repository_intelligence.context_builder import IndexCandidate
    from app.modules.repository_intelligence.indexer import last_completed

    if await last_completed(db, project_id, branch) is None:
        return []
    query = " ".join(t for t in query_texts if t)[:2000]
    svc = RepositorySearch(db)
    try:
        hits = await svc.search(org_id, project_id, branch, query, mode="hybrid", limit=limit)
    except Exception:  # noqa: BLE001 - e.g. embedding endpoint down: fall back to keyword-only
        hits = await svc.keyword(project_id, branch, query, limit)
    paths: list[tuple[str, str]] = []
    for h in hits:
        if h.path not in (p for p, _ in paths):
            paths.append((h.path, f"repository index ({'+'.join(h.sources)})"))
    seeds = list(dict.fromkeys((seed_paths or []) + [p for p, _ in paths[:5]]))
    for p in await svc.related_files(project_id, branch, seeds, limit=limit):
        if p not in (x for x, _ in paths):
            paths.append((p, "repository index (import neighbour)"))
    paths = paths[:limit]
    hashes = dict((await db.execute(select(RepositoryFile.path, RepositoryFile.content_hash).where(
        RepositoryFile.project_id == project_id, RepositoryFile.branch == branch,
        RepositoryFile.path.in_([p for p, _ in paths])))).all()) if paths else {}
    return [IndexCandidate(p, hashes.get(p), reason) for p, reason in paths]
