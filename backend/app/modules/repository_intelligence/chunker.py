"""Syntax-aware chunking (spec §9.1: never treat the repository as one text document).

Code files are split along Tree-sitter symbol boundaries: one chunk per top-level function/class; large classes
are split into a header chunk plus one chunk per method. Code between symbols (imports, module constants) becomes
``module`` chunks. Other text files are split into overlapping line windows. Every chunk is capped in size.
"""

import re
from dataclasses import dataclass

from app.modules.repository_intelligence.symbol_extractor import Symbol

MAX_CHUNK_CHARS = 6000


@dataclass
class Chunk:
    chunk_type: str  # function|class|method|module|section
    symbol_name: str | None
    start_line: int  # 1-based, inclusive
    end_line: int
    content: str


def _windows(lines: list[str], start: int, end: int, max_lines: int, overlap: int, chunk_type: str,
             symbol: str | None) -> list[Chunk]:
    """Split lines[start-1:end] into windows of at most ``max_lines`` (and MAX_CHUNK_CHARS)."""
    out: list[Chunk] = []
    i = start
    while i <= end:
        j = min(end, i + max_lines - 1)
        text = "\n".join(lines[i - 1:j])
        while len(text) > MAX_CHUNK_CHARS and j > i:
            j = i + (j - i) // 2
            text = "\n".join(lines[i - 1:j])
        if text.strip():
            out.append(Chunk(chunk_type, symbol, i, j, text[:MAX_CHUNK_CHARS]))
        if j >= end:
            break
        # overlap the next window, but always move forward
        i = j + 1 - overlap if j - i + 1 > overlap else j + 1
    return out


def chunk_file(content: str, symbols: list[Symbol], *, max_lines: int = 120, overlap: int = 10) -> list[Chunk]:
    lines = content.splitlines()
    n = len(lines)
    if n == 0:
        return []
    top = sorted((s for s in symbols if s.parent is None), key=lambda s: s.line)
    if not top:
        return _windows(lines, 1, n, max_lines, overlap, "section", None)

    chunks: list[Chunk] = []
    cursor = 1

    def gap(until: int) -> None:
        if until >= cursor:
            chunks.extend(_windows(lines, cursor, until, max_lines, overlap, "module", None))

    for sym in top:
        if sym.line < cursor:  # nested/overlapping definition already covered
            continue
        start, end = sym.line, min(sym.end_line, n)
        gap(start - 1)
        size = end - start + 1
        if size <= max_lines and len("\n".join(lines[start - 1:end])) <= MAX_CHUNK_CHARS:
            chunks.append(Chunk(sym.kind, sym.name, start, end, "\n".join(lines[start - 1:end])))
        else:
            members = sorted((s for s in symbols if s.parent == sym.name and start <= s.line <= end),
                             key=lambda s: s.line)
            if members:
                header_end = members[0].line - 1
                if header_end >= start:
                    chunks.extend(_windows(lines, start, header_end, max_lines, overlap, sym.kind, sym.name))
                inner = members[0].line
                for m in members:
                    if m.line < inner:
                        continue
                    if m.line > inner:
                        chunks.extend(_windows(lines, inner, m.line - 1, max_lines, overlap, sym.kind, sym.name))
                    m_end = min(m.end_line, end)
                    chunks.extend(_windows(lines, m.line, m_end, max_lines, overlap, "method",
                                           f"{sym.name}.{m.name}"))
                    inner = m_end + 1
                if inner <= end:
                    chunks.extend(_windows(lines, inner, end, max_lines, overlap, sym.kind, sym.name))
            else:
                chunks.extend(_windows(lines, start, end, max_lines, overlap, sym.kind, sym.name))
        cursor = end + 1
    gap(n)
    return chunks


_SPLIT = re.compile(r"_|(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])")
_IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]{2,}")


def split_identifier(word: str) -> list[str]:
    return [p.lower() for p in _SPLIT.split(word) if len(p) > 1]


def search_text(path: str, symbol: str | None, content: str) -> str:
    """Text for full-text indexing: path parts, symbol, content and identifiers split into words."""
    words: list[str] = []
    for ident in set(_IDENT.findall(content)):
        parts = split_identifier(ident)
        if len(parts) > 1:
            words.extend(parts)
    path_words = " ".join(re.split(r"[/._-]+", path))
    return f"{path_words} {symbol or ''} {' '.join(split_identifier(symbol or ''))}\n{content}\n{' '.join(words)}"
