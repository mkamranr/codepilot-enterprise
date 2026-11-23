"""Contract check: every API path the frontend calls must exist in the backend's OpenAPI schema.

    cd backend && uv run python ../scripts/development/check_api_paths.py

Exits 1 and lists the offending call sites if the frontend calls a method/path the backend does not serve.
"""

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

from app.main import create_app  # noqa: E402

METHODS = {"get": "GET", "post": "POST", "put": "PUT", "patch": "PATCH", "del": "DELETE"}
CALL = re.compile(r"\b(get|post|put|patch|del)\s*(?:<[^()]*?>)?\(\s*([`\"])(/[^`\"]*)\2")
RAW = re.compile(r"([`\"])(/api/v1/[^`\"]*)\1")
# Template placeholders that select one of several sibling endpoints, e.g. /approvals/{id}/${action}.
DYNAMIC_ACTIONS = {"/api/v1/approvals/{}/{}": ["approve", "reject", "request-changes"]}


def norm(path: str) -> str:
    return re.sub(r"\{[^}]+\}", "{}", re.sub(r"\$\{[^}]+\}", "{}", path)).split("?")[0]


def main() -> int:
    paths = create_app(run_bootstrap=False).openapi()["paths"]
    served = {(m.upper(), norm(p)) for p, ops in paths.items() for m in ops}
    served_paths = {norm(p) for p in paths}
    missing: list[str] = []
    checked = 0
    for f in sorted((ROOT / "frontend" / "src").rglob("*.ts*")):
        if "test" in f.relative_to(ROOT / "frontend" / "src").parts:
            continue
        text = f.read_text(encoding="utf-8")
        rel = f.relative_to(ROOT).as_posix()
        for m in CALL.finditer(text):
            method, path = METHODS[m.group(1)], norm("/api/v1" + m.group(3))
            checked += 1
            candidates = [path.rsplit("/", 1)[0] + "/" + a for a in DYNAMIC_ACTIONS.get(path, [])] or [path]
            if not all((method, c) in served for c in candidates):
                missing.append(f"{method} {path}  ({rel})")
        for m in RAW.finditer(text):
            checked += 1
            if norm(m.group(2)) not in served_paths:
                missing.append(f"ANY {norm(m.group(2))}  ({rel})")
    for line in missing:
        print("not served by backend:", line)
    print(f"{checked} frontend API calls checked, {len(missing)} not served")
    return 1 if missing else 0


if __name__ == "__main__":
    raise SystemExit(main())
