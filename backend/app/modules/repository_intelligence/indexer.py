"""Incremental repository indexing (spec §9, Phase 4).

One run = one ``repository_indexes`` row (history). The run downloads the branch head with the *triggering user's*
GitLab token (per-user OAuth; there is no service token), scans it with the exclusion rules, and only re-parses,
re-chunks and re-embeds files whose content hash changed. Removed files are dropped from Postgres and Qdrant.
A run on an unchanged commit with an unchanged embedding model finishes immediately as ``up_to_date``.
"""

import hashlib
import logging
import shutil
import uuid
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config import get_settings
from app.core.exceptions import ApplicationError
from app.database.models import (
    Project,
    RepositoryChunk,
    RepositoryDependency,
    RepositoryFile,
    RepositoryIndex,
    RepositorySymbol,
    User,
)
from app.modules.ai_providers.openai_compatible import OpenAICompatibleClient
from app.modules.approvals.policy_engine import PolicyService
from app.modules.gitlab.service import GitLabService
from app.modules.repository_intelligence.analysis import DependencyResolver, classify, extract_facts
from app.modules.repository_intelligence.chunker import chunk_file, search_text
from app.modules.repository_intelligence.file_scanner import ScannedFile, scan
from app.modules.repository_intelligence.settings import (
    EmbeddingRuntime,
    get_indexing_settings,
    resolve_embedding,
)
from app.modules.repository_intelligence.symbol_extractor import extract
from app.modules.repository_intelligence.vector_store import VectorStore
from app.modules.repository_intelligence.workspace import safe_extract

log = logging.getLogger(__name__)
FILE_BATCH = 200
DONE_STATES = ("completed", "up_to_date")
FRAMEWORKS = {
    "fastapi": "FastAPI", "django": "Django", "flask": "Flask", "sqlalchemy": "SQLAlchemy", "pytest": "pytest",
    "celery": "Celery", "pydantic": "Pydantic", "react": "React", "vue": "Vue", "@angular/core": "Angular",
    "next": "Next.js", "express": "Express", "@nestjs/core": "NestJS", "vite": "Vite", "jest": "Jest",
    "vitest": "Vitest", "spring-boot": "Spring Boot", "junit": "JUnit", "hibernate": "Hibernate",
    "gin-gonic": "Gin", "gorm": "GORM", "rails": "Rails", "laravel": "Laravel", "prisma": "Prisma",
    "typeorm": "TypeORM", "mongoose": "Mongoose", "alembic": "Alembic", "Microsoft.AspNetCore": "ASP.NET Core",
    "EntityFrameworkCore": "Entity Framework",
}
CODE_LANGS = {"python", "javascript", "typescript", "tsx", "java", "csharp", "go", "ruby", "php", "rust", "kotlin",
              "scala", "c", "cpp"}


def sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", errors="ignore")).hexdigest()


def embedding_key(runtime: EmbeddingRuntime | None) -> str | None:
    return f"{runtime.provider.key}:{runtime.model}" if runtime else None


async def last_completed(db: AsyncSession, project_id: uuid.UUID, branch: str) -> RepositoryIndex | None:
    return (await db.execute(select(RepositoryIndex).where(
        RepositoryIndex.project_id == project_id, RepositoryIndex.branch == branch,
        RepositoryIndex.status.in_(DONE_STATES)).order_by(RepositoryIndex.completed_at.desc()).limit(1))
    ).scalar_one_or_none()


class RepositoryIndexer:
    def __init__(self, session_factory: async_sessionmaker[AsyncSession], vectors: VectorStore | None = None) -> None:
        self.sf = session_factory
        self.vectors = vectors or VectorStore()

    async def _update(self, index_id: uuid.UUID, **fields) -> None:
        async with self.sf() as db:
            row = await db.get(RepositoryIndex, index_id)
            if row is None:
                return
            if "stats" in fields:
                fields["stats"] = {**(row.stats or {}), **fields["stats"], "updated_at": datetime.now(UTC).isoformat()}
            for k, v in fields.items():
                setattr(row, k, v)
            await db.commit()

    async def run(self, index_id: str | uuid.UUID) -> str:
        index_id = uuid.UUID(str(index_id))
        workdir = get_settings().repository_data_dir / "indexes" / str(index_id)
        try:
            return await self._run(index_id, workdir)
        except Exception as exc:  # noqa: BLE001 - every failure is recorded on the run
            message = exc.message if isinstance(exc, ApplicationError) else f"{type(exc).__name__}: {exc}"[:1000]
            log.warning("Repository index failed", extra={"index_id": str(index_id), "error": message})
            await self._update(index_id, status="failed", error=message, completed_at=datetime.now(UTC),
                               stats={"phase": "failed"})
            return "failed"
        finally:
            shutil.rmtree(workdir, ignore_errors=True)

    async def _run(self, index_id: uuid.UUID, workdir: Path) -> str:
        async with self.sf() as db:
            run = await db.get(RepositoryIndex, index_id)
            if run is None:
                return "missing"
            if run.status in (*DONE_STATES, "failed"):
                return run.status  # redelivered job
            project = await db.get(Project, run.project_id)
            user = await db.get(User, run.triggered_by_id) if run.triggered_by_id else None
            if project is None or user is None or not user.is_active:
                raise ApplicationError("The user who requested this index is no longer available.",
                                       code="index_user_missing")
            settings = await get_indexing_settings(db, run.organization_id)
            security = await PolicyService(db).security(run.organization_id, project.id)
            runtime, semantic_reason = await resolve_embedding(db, settings)
            prev = await last_completed(db, project.id, run.branch)
            run.status, run.started_at, run.error = "running", datetime.now(UTC), None
            run.stats = {"phase": "resolving", "updated_at": datetime.now(UTC).isoformat()}
            await db.commit()
            branch, org_id, full = run.branch, run.organization_id, run.mode == "full"
            gitlab = GitLabService(db, self.sf)
            instance = await gitlab.primary_instance(org_id, project.instance_id)
            async with gitlab.client_for(user, instance) as gl:
                head = await gl.get_branch(project.gitlab_project_id, branch)
                if head is None:
                    raise ApplicationError(f"Branch '{branch}' does not exist.", code="branch_not_found")
                sha = head["commit"]["id"]
                emb_key = embedding_key(runtime)
                if (not full and prev is not None and prev.commit_sha == sha
                        and (prev.stats or {}).get("embedding_key") == emb_key):
                    run.status, run.commit_sha, run.previous_commit_sha = "up_to_date", sha, prev.commit_sha
                    run.file_count, run.symbol_count, run.chunk_count = prev.file_count, prev.symbol_count, \
                        prev.chunk_count
                    run.summary, run.embedding_model, run.completed_at = prev.summary, prev.embedding_model, \
                        datetime.now(UTC)
                    run.stats = {**(prev.stats or {}), "phase": "done", "files_added": 0, "files_changed": 0,
                                 "files_removed": 0, "chunks_embedded": 0, "duration_ms": 0}
                    await db.commit()
                    return "up_to_date"
                await self._stats(db, run, phase="downloading", commit_sha=sha)
                archive = await gl.download_archive(project.gitlab_project_id, sha,
                                                    security.max_repository_size_mb * 1024 * 1024)
            gitlab_project_id = project.gitlab_project_id
            prev_sha = prev.commit_sha if prev else None
            prev_emb_key = (prev.stats or {}).get("embedding_key") if prev else None

        started = datetime.now(UTC)
        await self._update(index_id, commit_sha=sha, previous_commit_sha=prev_sha, stats={"phase": "scanning"})
        shutil.rmtree(workdir, ignore_errors=True)
        safe_extract(archive, workdir, security)
        del archive
        files = scan(workdir, security, settings.exclude_patterns, max_files=settings.max_files)
        manifests = {}
        for f in files:
            if f.is_manifest and len(manifests) < 40:
                manifests[f.path] = (workdir / f.path).read_text(encoding="utf-8", errors="ignore")[:20000]

        counts = Counter()
        removed_chunk_ids: list[uuid.UUID] = []
        async with self.sf() as db:
            if full:
                removed_chunk_ids += list((await db.execute(select(RepositoryChunk.id).where(
                    RepositoryChunk.project_id == run.project_id, RepositoryChunk.branch == branch))).scalars())
                await db.execute(delete(RepositoryFile).where(RepositoryFile.project_id == run.project_id,
                                                              RepositoryFile.branch == branch))
                await db.commit()
            existing = {p: (fid, h) for fid, p, h in (await db.execute(select(
                RepositoryFile.id, RepositoryFile.path, RepositoryFile.content_hash).where(
                RepositoryFile.project_id == run.project_id, RepositoryFile.branch == branch))).all()}

        project_id = run.project_id
        seen: set[str] = set()
        unchanged_ids: list[uuid.UUID] = []
        for start in range(0, len(files), FILE_BATCH):
            batch = files[start:start + FILE_BATCH]
            async with self.sf() as db:
                children: list = []
                for f in batch:
                    try:
                        content = (workdir / f.path).read_text(encoding="utf-8")
                    except (UnicodeDecodeError, OSError):
                        continue
                    seen.add(f.path)
                    digest = sha256(content)
                    old = existing.get(f.path)
                    if old and old[1] == digest:
                        unchanged_ids.append(old[0])
                        counts["files_unchanged"] += 1
                        continue
                    if old:
                        removed_chunk_ids += list((await db.execute(select(RepositoryChunk.id).where(
                            RepositoryChunk.file_id == old[0]))).scalars())
                        await db.execute(delete(RepositoryFile).where(RepositoryFile.id == old[0]))
                        counts["files_changed"] += 1
                    else:
                        counts["files_added"] += 1
                    children += self._add_file(db, org_id, project_id, branch, sha, f, content, digest, settings)
                await db.flush()  # file rows first: symbols/chunks reference them
                db.add_all(children)
                await db.commit()
            await self._update(index_id, stats={"phase": "parsing", "files_total": len(files),
                                                "files_processed": min(start + FILE_BATCH, len(files)), **counts})

        async with self.sf() as db:
            gone = [(fid, p) for p, (fid, _) in existing.items() if p not in seen] if not full else []
            for fid, _ in gone:
                removed_chunk_ids += list((await db.execute(select(RepositoryChunk.id).where(
                    RepositoryChunk.file_id == fid))).scalars())
            if gone:
                await db.execute(delete(RepositoryFile).where(RepositoryFile.id.in_([g[0] for g in gone])))
            counts["files_removed"] = len(gone)
            for i in range(0, len(unchanged_ids), 1000):
                await db.execute(update(RepositoryFile).where(RepositoryFile.id.in_(unchanged_ids[i:i + 1000]))
                                 .values(indexed_commit=sha))
            await self._rebuild_dependencies(db, project_id, branch, manifests)
            await db.commit()

        semantic = await self._embed(index_id, org_id, project_id, gitlab_project_id, branch, sha, runtime,
                                     semantic_reason, settings.embedding_batch_size, removed_chunk_ids,
                                     model_changed=prev_emb_key != embedding_key(runtime) or full)

        async with self.sf() as db:
            run = await db.get(RepositoryIndex, index_id)
            summary = await build_summary(db, project_id, branch, manifests)
            run.summary = summary
            run.file_count = summary["files"]
            run.symbol_count = summary["symbols"]
            run.chunk_count = summary["chunks"]
            run.embedding_model = runtime.label if runtime and semantic.get("status") == "ready" else None
            run.status, run.completed_at = "completed", datetime.now(UTC)
            run.stats = {**(run.stats or {}), **counts, **semantic, "phase": "done", "files_total": len(files),
                         "files_processed": len(files), "embedding_key": embedding_key(runtime)
                         if semantic.get("status") == "ready" else None,
                         "duration_ms": int((datetime.now(UTC) - started).total_seconds() * 1000),
                         "updated_at": datetime.now(UTC).isoformat()}
            await db.commit()
        log.info("Repository indexed", extra={"index_id": str(index_id), **counts})
        return "completed"

    async def _stats(self, db: AsyncSession, run: RepositoryIndex, **fields) -> None:
        run.stats = {**(run.stats or {}), **fields, "updated_at": datetime.now(UTC).isoformat()}
        await db.commit()

    def _add_file(self, db: AsyncSession, org_id, project_id, branch: str, sha: str, f: ScannedFile, content: str,
                  digest: str, settings) -> list:
        """Adds the file row; returns its symbol/chunk rows for the caller to add after flushing files."""
        symbols, imports = extract(content, f.language)
        facts = extract_facts(content) if f.language in CODE_LANGS else {}
        row = RepositoryFile(id=uuid.uuid4(), organization_id=org_id, project_id=project_id, branch=branch,
                             path=f.path, language=f.language, role=classify(f, facts), size=f.size,
                             line_count=content.count("\n") + 1, content_hash=digest, imports=imports[:300],
                             facts=facts, indexed_commit=sha, updated_at=datetime.now(UTC))
        db.add(row)
        children: list = []
        for s in symbols[:2000]:
            children.append(RepositorySymbol(file_id=row.id, project_id=project_id, branch=branch, path=f.path,
                                    name=s.name[:500], kind=s.kind, parent=(s.parent or None) and s.parent[:500],
                                    line=s.line, end_line=s.end_line))
        for i, ch in enumerate(chunk_file(content, symbols, max_lines=settings.chunk_max_lines,
                                          overlap=settings.chunk_overlap_lines)[:2000]):
            children.append(RepositoryChunk(
                                   file_id=row.id, organization_id=org_id, project_id=project_id, branch=branch,
                                   path=f.path, language=f.language, chunk_index=i, chunk_type=ch.chunk_type,
                                   symbol_name=ch.symbol_name and ch.symbol_name[:500], start_line=ch.start_line,
                                   end_line=ch.end_line, content=ch.content,
                                   search_text=search_text(f.path, ch.symbol_name, ch.content),
                                   content_hash=sha256(ch.content), embedded=False))
        return children

    async def _rebuild_dependencies(self, db: AsyncSession, project_id, branch: str, manifests: dict) -> None:
        await db.execute(delete(RepositoryDependency).where(RepositoryDependency.project_id == project_id,
                                                            RepositoryDependency.branch == branch))
        rows = (await db.execute(select(RepositoryFile.id, RepositoryFile.path, RepositoryFile.language,
                                        RepositoryFile.imports).where(RepositoryFile.project_id == project_id,
                                                                      RepositoryFile.branch == branch))).all()
        resolver = DependencyResolver([r.path for r in rows], {k.rsplit("/", 1)[-1]: v for k, v in manifests.items()})
        for fid, path, language, imports in rows:
            for module, target in resolver.resolve(path, language, imports or []):
                db.add(RepositoryDependency(file_id=fid, project_id=project_id, branch=branch, source_path=path,
                                            target_path=target, module=module[:1000], external=target is None))

    async def _embed(self, index_id, org_id, project_id, gitlab_project_id, branch, sha,
                     runtime: EmbeddingRuntime | None, reason: str | None, batch_size: int,
                     removed_chunk_ids: list[uuid.UUID], *, model_changed: bool) -> dict:
        if removed_chunk_ids:
            try:
                await self.vectors.delete(removed_chunk_ids)
            except Exception as exc:  # noqa: BLE001 - stale vectors are filtered out at query time anyway
                log.warning("Could not delete stale vectors: %s", exc)
        if runtime is None:
            return {"status": "disabled", "reason": reason}
        embedded = tokens = 0
        try:
            if model_changed:
                await self.vectors.delete_scope(org_id, project_id, branch)
                async with self.sf() as db:
                    await db.execute(update(RepositoryChunk).where(RepositoryChunk.project_id == project_id,
                                                                   RepositoryChunk.branch == branch)
                                     .values(embedded=False))
                    await db.commit()
            async with OpenAICompatibleClient(runtime.provider) as client:
                while True:
                    async with self.sf() as db:
                        chunks = list((await db.execute(select(RepositoryChunk).where(
                            RepositoryChunk.project_id == project_id, RepositoryChunk.branch == branch,
                            RepositoryChunk.embedded.is_(False)).order_by(RepositoryChunk.path,
                                                                          RepositoryChunk.chunk_index)
                            .limit(batch_size))).scalars())
                        if not chunks:
                            break
                        texts = [f"{c.path}\n{c.symbol_name or ''}\n{c.content}"[:8000] for c in chunks]
                        vectors, used = await client.embed(runtime.model, texts)
                        await self.vectors.upsert(len(vectors[0]), [
                            (c.id, vec, {"organization_id": str(org_id), "project_id": str(project_id),
                                         "repository_id": str(gitlab_project_id), "branch": branch,
                                         "file_path": c.path, "language": c.language, "symbol_name": c.symbol_name,
                                         "chunk_type": c.chunk_type, "start_line": c.start_line,
                                         "end_line": c.end_line, "commit_sha": sha, "content_hash": c.content_hash,
                                         "visibility": "project"})
                            for c, vec in zip(chunks, vectors, strict=True)])
                        for c in chunks:
                            c.embedded = True
                        await db.commit()
                    embedded += len(chunks)
                    tokens += used
                    await self._update(index_id, stats={"phase": "embedding", "chunks_embedded": embedded})
        except Exception as exc:  # noqa: BLE001 - keyword/symbol index stays usable
            message = exc.message if isinstance(exc, ApplicationError) else f"{type(exc).__name__}: {exc}"
            log.warning("Embedding failed; index completes without semantic search", extra={"error": message})
            return {"status": "failed", "reason": message[:500], "chunks_embedded": embedded,
                    "embedding_tokens": tokens}
        return {"status": "ready", "reason": None, "chunks_embedded": embedded, "embedding_tokens": tokens}


async def build_summary(db: AsyncSession, project_id, branch: str, manifests: dict[str, str] | None = None) -> dict:
    files = (await db.execute(select(RepositoryFile.path, RepositoryFile.language, RepositoryFile.role,
                                     RepositoryFile.line_count, RepositoryFile.facts).where(
        RepositoryFile.project_id == project_id, RepositoryFile.branch == branch))).all()
    symbols = (await db.execute(select(RepositorySymbol.kind, func.count()).where(
        RepositorySymbol.project_id == project_id, RepositorySymbol.branch == branch)
        .group_by(RepositorySymbol.kind))).all()
    chunks = (await db.execute(select(func.count()).select_from(RepositoryChunk).where(
        RepositoryChunk.project_id == project_id, RepositoryChunk.branch == branch))).scalar_one()
    deps = (await db.execute(select(RepositoryDependency.external, func.count()).where(
        RepositoryDependency.project_id == project_id, RepositoryDependency.branch == branch)
        .group_by(RepositoryDependency.external))).all()
    langs: Counter[str] = Counter()
    lines: Counter[str] = Counter()
    roles: Counter[str] = Counter()
    dirs: Counter[str] = Counter()
    endpoints, models = [], []
    for path, language, role, line_count, facts in files:
        roles[role] += 1
        if language in CODE_LANGS:
            langs[language] += 1
            lines[language] += line_count
        dirs[path.split("/", 1)[0] + "/" if "/" in path else "(root)"] += 1
        for e in (facts or {}).get("endpoints", []):
            endpoints.append({**e, "file": path})
        for m in (facts or {}).get("models", []):
            models.append({**m, "file": path})
    manifest_text = "\n".join((manifests or {}).values())
    frameworks = sorted({label for key, label in FRAMEWORKS.items() if key in manifest_text})
    sym_counts = {k: n for k, n in symbols}
    dep_counts = {("external" if ext else "internal"): n for ext, n in deps}
    return {
        "files": len(files), "symbols": sum(sym_counts.values()), "chunks": chunks,
        "languages": [{"language": k, "files": n, "lines": lines[k]} for k, n in langs.most_common()],
        "roles": dict(roles), "symbol_kinds": sym_counts, "top_directories": dict(dirs.most_common(15)),
        "frameworks": frameworks, "manifests": sorted((manifests or {}).keys())[:40],
        "api_endpoints": {"count": len(endpoints), "items": endpoints[:50]},
        "data_models": {"count": len(models), "items": models[:50]},
        "test_files": roles.get("test", 0), "dependencies": dep_counts,
    }
