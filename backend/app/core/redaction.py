"""Secret redaction for logs, sandbox output and event messages."""

import re
from typing import Any

REDACTED = "[REDACTED]"

_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----"), REDACTED),
    (re.compile(r"\bgl(?:pat|oas|rt|cbt|ptt|dt|ft|imt|soat|agent)-[A-Za-z0-9_\-]{10,}"), REDACTED),
    (re.compile(r"(?i)\b(bearer\s+)[A-Za-z0-9_\-\.=:/+]{8,}"), r"\g<1>" + REDACTED),
    (re.compile(r"(?i)(oauth2:)[^@\s]+(@)"), r"\g<1>" + REDACTED + r"\g<2>"),
    (re.compile(r"\bsk-[A-Za-z0-9_\-]{16,}"), REDACTED),
    (re.compile(r"\bAKIA[0-9A-Z]{16}\b"), REDACTED),
]

_KV_PATTERN = re.compile(
    r"(?i)([\"']?(?:access_token|refresh_token|client_secret|api_key|apikey|password|passwd|secret|token|"
    r"private_token|private-token)[\"']?\s*[:=]\s*[\"']?)([^\"'\s,}&]+)"
)

SENSITIVE_KEYS = {
    "access_token",
    "refresh_token",
    "client_secret",
    "api_key",
    "password",
    "secret",
    "token",
    "private_token",
    "authorization",
    "code_verifier",
}


def redact_text(text: str | None, extra_secrets: list[str] | None = None) -> str:
    if not text:
        return text or ""
    out = text
    for secret in extra_secrets or []:
        if secret and len(secret) >= 6:
            out = out.replace(secret, REDACTED)
    for pattern, replacement in _PATTERNS:
        out = pattern.sub(replacement, out)
    out = _KV_PATTERN.sub(lambda m: f"{m.group(1)}{REDACTED}", out)
    return out


def redact_value(value: Any) -> Any:
    """Recursively redact sensitive keys in dict/list structures."""
    if isinstance(value, dict):
        return {
            k: (REDACTED if isinstance(k, str) and k.lower() in SENSITIVE_KEYS and v else redact_value(v))
            for k, v in value.items()
        }
    if isinstance(value, list):
        return [redact_value(v) for v in value]
    if isinstance(value, str):
        return redact_text(value)
    return value
