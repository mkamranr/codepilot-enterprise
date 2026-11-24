"""Secret scanning for generated changes (spec §13.9 "Secret scanning enabled").

Used before a coding change is written to the workspace and again before anything is committed or sent to GitLab
(commit message, merge request description, added diff lines). Detection is pattern based (well-known token
formats, private keys, credentials in URLs) plus quoted literal assignments to secret-like names whose value looks
random. Placeholders and environment lookups are ignored, so ordinary code such as ``password = form.password`` or
``api_key = os.environ["API_KEY"]`` is not flagged.
"""

import math
import re
from dataclasses import dataclass


@dataclass(frozen=True)
class SecretFinding:
    kind: str
    line: int  # 1-based line in the scanned text
    preview: str  # redacted preview, safe to log/show

    def as_dict(self) -> dict:
        return {"kind": self.kind, "line": self.line, "preview": self.preview}


_TOKEN_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("private_key", re.compile(r"-----BEGIN (?:[A-Z]+ )*PRIVATE KEY-----")),
    ("gitlab_token", re.compile(r"\bgl(?:pat|oas|rt|cbt|ptt|dt|ft|imt|soat|agent)-[A-Za-z0-9_\-]{20,}")),
    ("github_token", re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{36,}|github_pat_[A-Za-z0-9_]{60,})")),
    ("aws_access_key", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("google_api_key", re.compile(r"\bAIza[0-9A-Za-z_\-]{35}\b")),
    ("slack_token", re.compile(r"\bxox[abposr]-[A-Za-z0-9-]{10,}")),
    ("stripe_key", re.compile(r"\b(?:sk|rk)_live_[A-Za-z0-9]{20,}")),
    ("openai_style_key", re.compile(r"\bsk-(?:proj-)?[A-Za-z0-9_\-]{32,}")),
    ("jwt", re.compile(r"\beyJ[A-Za-z0-9_\-]{10,}\.eyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}")),
    ("url_credentials", re.compile(r"\b[a-z][a-z0-9+.\-]*://([^\s:/@'\"]*):([^\s@/'\"]{6,})@[^\s'\"]+", re.I)),
]

_ASSIGNMENT = re.compile(
    r"(?i)(?P<name>[A-Za-z0-9_.\-]*(?:password|passwd|pwd|secret|api[_\-]?key|apikey|access[_\-]?key|"
    r"auth[_\-]?token|access[_\-]?token|private[_\-]?key|client[_\-]?secret|token)[A-Za-z0-9_\-]*)[\"']?\s*"
    r"(?::|=|:=|=>)\s*(?P<q>[\"'`])(?P<value>[^\"'`\n]{8,})(?P=q)")

_PLACEHOLDER = re.compile(
    r"(?i)^(?:x+|\*+|\.+|<[^>]*>|\$\{[^}]*\}|\{\{[^}]*\}\}|%\([^)]*\)s|%s|changeme|change[_\-]?me|example|"
    r"your[_\-].*|dummy.*|test.*|fake.*|sample.*|placeholder.*|redacted|\[redacted\]|none|null|password|secret|"
    r".*_here|todo.*)$")


def _entropy(value: str) -> float:
    counts = {c: value.count(c) for c in set(value)}
    return -sum(n / len(value) * math.log2(n / len(value)) for n in counts.values())


def _looks_random(value: str) -> bool:
    if _PLACEHOLDER.match(value.strip()) or " " in value.strip():
        return False
    classes = sum(bool(re.search(p, value)) for p in (r"[a-z]", r"[A-Z]", r"[0-9]", r"[^A-Za-z0-9]"))
    return len(value) >= 12 and classes >= 3 and _entropy(value) >= 3.0


def _preview(line: str, start: int, end: int) -> str:
    secret = line[start:end]
    shown = secret[:4] + "…" if len(secret) > 8 else "…"
    return (line[:start] + shown + line[end:]).strip()[:160]


def scan_text(text: str | None) -> list[SecretFinding]:
    findings: list[SecretFinding] = []
    for no, line in enumerate((text or "").splitlines(), 1):
        hit = False
        for kind, pattern in _TOKEN_PATTERNS:
            m = pattern.search(line)
            if m and kind == "url_credentials":
                user, pw = m.group(1), m.group(2)
                if pw == user or _PLACEHOLDER.match(pw) or pw.startswith(("$", "%", "{", "<")):
                    continue
                s, e = m.span(2)
                findings.append(SecretFinding(kind, no, _preview(line, s, e)))
                hit = True
                break
            if m:
                s, e = m.span()
                findings.append(SecretFinding(kind, no, _preview(line, s, e)))
                hit = True
                break
        if hit:
            continue
        for m in _ASSIGNMENT.finditer(line):
            if _looks_random(m.group("value")):
                findings.append(SecretFinding("hardcoded_credential", no, _preview(line, *m.span("value"))))
                break
    return findings


def scan_added_lines(diff: str) -> list[SecretFinding]:
    """Scan only the lines a unified diff adds (pre-existing repository content is not the agent's doing)."""
    added = [ln[1:] for ln in (diff or "").splitlines() if ln.startswith("+") and not ln.startswith("+++")]
    return scan_text("\n".join(added))
