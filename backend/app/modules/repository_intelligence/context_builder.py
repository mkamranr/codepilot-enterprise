"""Builds bounded repository context for agents (spec §9.4). Never sends whole repositories to the LLM.

Retrieval combines (1) explicit path hints from earlier agents, (2) ranked candidates from the persistent
repository index (hybrid semantic + keyword search, plus import neighbours) and (3) keyword + symbol scoring over
the task workspace. File content always comes from the task workspace - the actual commit being modified - and
index candidates are checked against it: files that no longer exist are dropped, changed files are flagged
(spec §9.3: "retrieved context must always be checked against the actual repository version").
"""

import re
from collections import Counter
from dataclasses import dataclass, field

from app.modules.repository_intelligence.file_scanner import ScannedFile, scan
from app.modules.repository_intelligence.symbol_extractor import extract
from app.modules.repository_intelligence.workspace import Workspace, sha256

STOPWORDS = {"the", "and", "for", "with", "that", "this", "from", "when", "into", "should", "would", "could",
             "issue", "bug", "fix", "add", "are", "not", "but", "have", "has", "was", "were", "will", "can",
             "expected", "actual", "steps", "reproduce", "return", "returns", "true", "false", "none", "null"}


def estimate_tokens(text: str) -> int:
    return max(1, len(text) // 4)


def terms_from(*texts: str) -> list[str]:
    words: Counter[str] = Counter()
    for t in texts:
        for w in re.findall(r"[A-Za-z_][A-Za-z0-9_]{2,}", t or ""):
            lw = w.lower()
            if lw not in STOPWORDS:
                words[lw] += 1
                # split snake/camel case into parts too
                for part in re.split(r"_|(?<=[a-z])(?=[A-Z])", w):
                    if len(part) > 2 and part.lower() not in STOPWORDS:
                        words[part.lower()] += 0.5
    return [w for w, _ in words.most_common(40)]


@dataclass
class ContextFile:
    path: str
    content: str
    truncated: bool
    score: float
    reason: str


@dataclass
class RepositorySnapshot:
    files: list[ScannedFile]
    languages: dict[str, int]
    outline: list[str]
    manifests: dict[str, str]
    symbols: dict[str, list[str]] = field(default_factory=dict)
    test_files: list[str] = field(default_factory=list)


def snapshot(ws: Workspace, max_manifest_chars: int = 4000, max_symbol_files: int = 150) -> RepositorySnapshot:
    files = scan(ws.work, ws.security)
    langs: Counter[str] = Counter(f.language for f in files if f.language and f.language not in
                                  ("markdown", "json", "yaml", "toml"))
    dirs: Counter[str] = Counter()
    for f in files:
        parts = f.path.split("/")
        for depth in range(1, min(3, len(parts))):
            dirs["/".join(parts[:depth]) + "/"] += 1
    outline = [f"{d} ({n} files)" for d, n in sorted(dirs.items())][:120] + \
              [f.path for f in files if "/" not in f.path][:40]
    manifests = {}
    for f in files:
        if f.is_manifest and len(manifests) < 15:
            content = ws.read(f.path) or ""
            manifests[f.path] = content[:max_manifest_chars]
    symbols: dict[str, list[str]] = {}
    code_files = [f for f in files if f.language in ("python", "javascript", "typescript", "tsx", "java", "csharp",
                                                     "go")]
    for f in code_files[:max_symbol_files]:
        content = ws.read(f.path) or ""
        syms, _ = extract(content, f.language)
        if syms:
            symbols[f.path] = [f"{s.kind} {s.parent + '.' if s.parent else ''}{s.name} (L{s.line})" for s in syms][:40]
    return RepositorySnapshot(files=files, languages=dict(langs.most_common()), outline=outline,
                              manifests=manifests, symbols=symbols, test_files=[f.path for f in files if f.is_test])


@dataclass
class IndexCandidate:
    path: str
    content_hash: str | None  # hash recorded by the index (None: hash unknown)
    reason: str


def build_context(ws: Workspace, *, query_texts: list[str], hint_files: list[str] | None = None,
                  token_budget: int = 12000, max_file_tokens: int = 4000,
                  snap: RepositorySnapshot | None = None,
                  index_candidates: list[IndexCandidate] | None = None) -> list[ContextFile]:
    snap = snap or snapshot(ws)
    terms = terms_from(*query_texts)
    hints = [h.strip().lstrip("/") for h in (hint_files or []) if h and h.strip()]
    scored: list[tuple[float, str, str]] = []
    known = {f.path for f in snap.files}
    for path in hints:
        if path in known:
            scored.append((1000.0, path, "referenced by analysis"))
    taken = set(hints)
    for rank, cand in enumerate(index_candidates or []):
        if cand.path in taken or cand.path not in known:
            continue  # not in this workspace (deleted/excluded since indexing) -> never sent
        current = sha256(ws.read(cand.path))
        verified = cand.content_hash is None or cand.content_hash == current
        reason = cand.reason if verified else f"{cand.reason}; changed since indexing, current version used"
        scored.append((500.0 - rank, cand.path, reason))
        taken.add(cand.path)
    for f in snap.files:
        if f.path in taken or f.language in (None, "json", "markdown") and not f.is_manifest:
            continue
        content = (ws.read(f.path) or "").lower()
        if not content:
            continue
        path_l = f.path.lower()
        score = 0.0
        for i, t in enumerate(terms):
            weight = 1.0 / (1 + i * 0.05)
            if t in path_l:
                score += 6 * weight
            hits = content.count(t)
            if hits:
                score += min(hits, 10) * weight
        sym_text = " ".join(snap.symbols.get(f.path, [])).lower()
        score += sum(3 for t in terms if t in sym_text)
        if f.is_test:
            score *= 0.8
        if score > 0:
            scored.append((score, f.path, "keyword/symbol match"))
    scored.sort(key=lambda x: -x[0])
    out: list[ContextFile] = []
    used = 0
    for score, path, reason in scored:
        content = ws.read(path)
        if content is None:
            continue
        tokens = estimate_tokens(content)
        truncated = False
        if tokens > max_file_tokens:
            content = content[: max_file_tokens * 4] + "\n... [truncated]"
            tokens, truncated = max_file_tokens, True
        if used + tokens > token_budget:
            if used > token_budget * 0.8:
                break
            continue
        used += tokens
        out.append(ContextFile(path, content, truncated, score, reason))
    return out
