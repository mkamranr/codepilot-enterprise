"""Repository file scanning with exclusions (spec §9.2): .gitignore, .dockerignore, defaults, binaries,
sensitive files."""

from dataclasses import dataclass
from pathlib import Path

import pathspec

from app.modules.approvals.policy_engine import SecurityPolicy

DEFAULT_EXCLUDES = [".git/", "node_modules/", "venv/", ".venv/", "__pycache__/", "dist/", "build/", "coverage/",
                    "vendor/", "bin/", "obj/", "*.lock", "*.min.js", "*.map", ".codepilot/", "*.pyc", ".idea/",
                    ".vscode/", "target/", ".gradle/", ".next/", ".nuxt/", "package-lock.json", "yarn.lock",
                    "pnpm-lock.yaml"]
BINARY_EXT = {".png", ".jpg", ".jpeg", ".gif", ".ico", ".pdf", ".zip", ".gz", ".tar", ".jar", ".war", ".exe",
              ".dll", ".so", ".dylib", ".class", ".woff", ".woff2", ".ttf", ".eot", ".mp4", ".mp3", ".bin",
              ".webp", ".bmp", ".psd", ".sqlite", ".db"}
LANGUAGES = {".py": "python", ".js": "javascript", ".jsx": "javascript", ".ts": "typescript", ".tsx": "tsx",
             ".java": "java", ".cs": "csharp", ".go": "go", ".rb": "ruby", ".php": "php", ".rs": "rust",
             ".kt": "kotlin", ".scala": "scala", ".c": "c", ".h": "c", ".cpp": "cpp", ".hpp": "cpp",
             ".sql": "sql", ".sh": "bash", ".yml": "yaml", ".yaml": "yaml", ".json": "json", ".toml": "toml",
             ".md": "markdown", ".html": "html", ".css": "css", ".scss": "scss", ".vue": "vue", ".xml": "xml",
             ".tf": "hcl", ".gradle": "groovy"}
MANIFESTS = {"pyproject.toml", "requirements.txt", "setup.py", "setup.cfg", "Pipfile", "package.json",
             "tsconfig.json", "pom.xml", "build.gradle", "build.gradle.kts", "go.mod", "Cargo.toml", "Gemfile",
             "composer.json", "Dockerfile", "docker-compose.yml", "Makefile", "pytest.ini", "tox.ini",
             "jest.config.js", "vite.config.ts", ".gitlab-ci.yml", "alembic.ini", "manage.py"}


@dataclass
class ScannedFile:
    path: str
    language: str | None
    size: int
    is_test: bool
    is_manifest: bool


def _spec_from(root: Path, name: str) -> list[str]:
    f = root / name
    if f.is_file():
        try:
            return [ln for ln in f.read_text(encoding="utf-8", errors="ignore").splitlines()
                    if ln.strip() and not ln.startswith("#")]
        except OSError:
            return []
    return []


def scan(root: Path, security: SecurityPolicy | None = None, extra_excludes: list[str] | None = None,
         max_files: int = 20_000) -> list[ScannedFile]:
    security = security or SecurityPolicy()
    patterns = DEFAULT_EXCLUDES + _spec_from(root, ".gitignore") + _spec_from(root, ".dockerignore") + \
        (extra_excludes or [])
    spec = pathspec.PathSpec.from_lines("gitwildmatch", patterns)
    out: list[ScannedFile] = []
    for p in sorted(root.rglob("*")):
        if not p.is_file() or p.is_symlink():
            continue
        rel = p.relative_to(root).as_posix()
        if spec.match_file(rel) or p.suffix.lower() in BINARY_EXT or security.is_sensitive_file(rel):
            continue
        size = p.stat().st_size
        if size > security.max_file_size_kb * 1024:
            continue
        name = p.name
        parts = rel.lower().split("/")
        is_test = any(x in ("test", "tests", "__tests__", "spec") for x in parts[:-1]) or \
            name.startswith("test_") or ".test." in name or ".spec." in name or name.endswith("_test.go") or \
            name.endswith("Tests.cs") or name.endswith("Test.java")
        out.append(ScannedFile(rel, LANGUAGES.get(p.suffix.lower()), size, is_test, name in MANIFESTS))
        if len(out) >= max_files:
            break
    return out
