"""File roles, extracted facts (API definitions, database models) and import → file dependency resolution."""

import posixpath
import re
from collections.abc import Iterable

from app.modules.repository_intelligence.file_scanner import ScannedFile

ROLES = ("source", "test", "api", "model", "config", "docs", "build")
_DOC_LANGS = {"markdown"}
_CONFIG_LANGS = {"yaml", "json", "toml", "xml", "hcl"}
_BUILD_NAMES = {"Dockerfile", "Makefile", ".gitlab-ci.yml", "docker-compose.yml", "Jenkinsfile"}

# (regex, method group index or fixed method, path group index)
_ROUTE_PATTERNS: list[tuple[re.Pattern[str], int | str, int]] = [
    # FastAPI / Flask / Starlette style decorators: @router.get("/x"), @app.route("/x")
    (re.compile(r"@\w+\.(get|post|put|patch|delete|route|api_route)\(\s*[rf]?['\"]([^'\"]*)['\"]"), 1, 2),
    # Express / Koa / Fastify: router.get('/x', ...)
    (re.compile(r"\b(?:router|app|server|api)\.(get|post|put|patch|delete|all)\(\s*['\"`](/[^'\"`]*)['\"`]"), 1, 2),
    # Spring: @GetMapping("/x"), @RequestMapping(value = "/x")
    (re.compile(r"@(Get|Post|Put|Patch|Delete|Request)Mapping\(\s*(?:value\s*=\s*|path\s*=\s*)?['\"]([^'\"]*)['\"]"),
     1, 2),
    # ASP.NET: [HttpGet("x")], [Route("x")]
    (re.compile(r"\[(HttpGet|HttpPost|HttpPut|HttpPatch|HttpDelete|Route)\(\s*['\"]([^'\"]*)['\"]"), 1, 2),
]
_MODEL_PATTERNS = [
    re.compile(r"class\s+(\w+)\s*\([^)]*\b(?:Base|Model|db\.Model|models\.Model|DeclarativeBase|SQLModel|Document)\b"),
    re.compile(r"@Entity[\s\S]{0,200}?class\s+(\w+)"),
    re.compile(r"\bmodel\s+(\w+)\s*\{"),  # Prisma
    re.compile(r"(?:const|let)\s+(\w+)\s*=\s*(?:new\s+)?(?:mongoose\.)?(?:model|Schema)\("),
    re.compile(r"class\s+(\w+)\s*:\s*DbContext"),
]


def _method(match: re.Match[str], spec: int | str) -> str:
    m = match.group(spec) if isinstance(spec, int) else spec
    m = m.lower().removeprefix("http").removesuffix("mapping")
    return {"route": "any", "api_route": "any", "request": "any", "all": "any"}.get(m, m).upper()


def extract_facts(content: str) -> dict:
    endpoints, seen = [], set()
    for pattern, method_spec, path_group in _ROUTE_PATTERNS:
        for m in pattern.finditer(content):
            line = content.count("\n", 0, m.start()) + 1
            key = (_method(m, method_spec), m.group(path_group) or "/", line)
            if key not in seen:  # e.g. "@app.get(...)" matches both the decorator and the Express pattern
                seen.add(key)
                endpoints.append({"method": key[0], "path": key[1], "line": line})
    endpoints.sort(key=lambda e: e["line"])
    models = []
    for pattern in _MODEL_PATTERNS:
        for m in pattern.finditer(content):
            models.append({"name": m.group(1), "line": content.count("\n", 0, m.start()) + 1})
    facts: dict = {}
    if endpoints:
        facts["endpoints"] = endpoints[:200]
    if models:
        facts["models"] = models[:200]
    return facts


def classify(f: ScannedFile, facts: dict) -> str:
    name = f.path.rsplit("/", 1)[-1]
    if f.is_test:
        return "test"
    if facts.get("endpoints"):
        return "api"
    if facts.get("models"):
        return "model"
    if name in _BUILD_NAMES or name.startswith("Dockerfile"):
        return "build"
    if f.language in _DOC_LANGS or name.lower().startswith(("readme", "changelog", "contributing")):
        return "docs"
    if f.is_manifest or f.language in _CONFIG_LANGS or name.endswith((".ini", ".cfg", ".env.example", ".conf")):
        return "config"
    return "source"


# ------------------------------------------------------------------ dependency resolution
_PY_IMPORT = re.compile(r"^\s*(?:from\s+(\.*[\w.]*)\s+import\s+([\w*, ()]+)|import\s+([\w., ]+))")
_JS_IMPORT = re.compile(r"""(?:from\s+|import\s*\(?\s*|require\(\s*)['"]([^'"]+)['"]""")
_JAVA_IMPORT = re.compile(r"import\s+(?:static\s+)?([\w.]+)\s*;")
_CS_USING = re.compile(r"using\s+(?:static\s+)?([\w.]+)\s*;")
_GO_IMPORT = re.compile(r'"([^"]+)"')
JS_EXT = ("", ".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".vue", "/index.ts", "/index.tsx", "/index.js",
          "/index.jsx")


def _python_modules(stmt: str) -> list[tuple[str, list[str]]]:
    m = _PY_IMPORT.match(stmt)
    if not m:
        return []
    if m.group(1) is not None:
        names = [n.strip().split(" as ")[0] for n in m.group(2).replace("(", "").replace(")", "").split(",")]
        return [(m.group(1), [n for n in names if n and n != "*"])]
    return [(mod.strip().split(" as ")[0], []) for mod in m.group(3).split(",") if mod.strip()]


class DependencyResolver:
    """Resolves import statements to repository files (python, js/ts, java, go) or external modules."""

    def __init__(self, paths: Iterable[str], manifests: dict[str, str] | None = None) -> None:
        self.paths = set(paths)
        self.by_suffix: dict[str, str] = {}
        for p in sorted(self.paths, key=len):
            self.by_suffix.setdefault(p.rsplit("/", 1)[-1], p)
        roots = {""} | {p.split("/", 1)[0] + "/" for p in self.paths if "/" in p}
        self.py_roots = [r for r in ("", "src/", "app/", "lib/") if r in roots or r == ""]
        self.go_module = None
        gomod = (manifests or {}).get("go.mod", "")
        if m := re.search(r"^module\s+(\S+)", gomod, re.M):
            self.go_module = m.group(1)

    def resolve(self, source: str, language: str | None, statements: list[str]) -> list[tuple[str, str | None]]:
        """[(module, target_path or None)] - None means external/unresolved."""
        out: list[tuple[str, str | None]] = []
        for stmt in statements:
            if language == "python":
                for module, names in _python_modules(stmt):
                    out.append((module, self._python(source, module, names)))
            elif language in ("javascript", "typescript", "tsx"):
                for m in _JS_IMPORT.finditer(stmt):
                    out.append((m.group(1), self._js(source, m.group(1))))
            elif language == "java":
                for m in _JAVA_IMPORT.finditer(stmt):
                    out.append((m.group(1), self._java(m.group(1))))
            elif language == "csharp":
                for m in _CS_USING.finditer(stmt):
                    out.append((m.group(1), None))
            elif language == "go":
                for m in _GO_IMPORT.finditer(stmt):
                    out.append((m.group(1), self._go(m.group(1))))
        seen: set[tuple[str, str | None]] = set()
        return [x for x in out if not (x in seen or seen.add(x))]

    def _first(self, candidates: Iterable[str]) -> str | None:
        return next((c for c in candidates if c in self.paths), None)

    def _python(self, source: str, module: str, names: list[str]) -> str | None:
        if module.startswith("."):
            level = len(module) - len(module.lstrip("."))
            base = posixpath.dirname(source)
            for _ in range(level - 1):
                base = posixpath.dirname(base)
            rest = module.lstrip(".").replace(".", "/")
            stem = posixpath.join(base, rest) if rest else base
            cands = [f"{stem}.py", f"{stem}/__init__.py"] + [f"{stem}/{n}.py" for n in names]
            return self._first(c.lstrip("/") for c in cands)
        rel = module.replace(".", "/")
        cands = []
        for root in self.py_roots:
            cands += [f"{root}{rel}.py", f"{root}{rel}/__init__.py"] + [f"{root}{rel}/{n}.py" for n in names]
        return self._first(cands)

    def _js(self, source: str, spec: str) -> str | None:
        if spec.startswith("."):
            stem = posixpath.normpath(posixpath.join(posixpath.dirname(source), spec))
        elif spec.startswith(("@/", "~/")):
            stem = "src/" + spec[2:]
        else:
            return None  # package import
        return self._first(stem + ext for ext in JS_EXT)

    def _java(self, fqcn: str) -> str | None:
        suffix = fqcn.replace(".", "/") + ".java"
        return next((p for p in self.paths if p.endswith(suffix)), None)

    def _go(self, path: str) -> str | None:
        if not self.go_module or not path.startswith(self.go_module):
            return None
        rel = path[len(self.go_module):].strip("/")
        return next((p for p in sorted(self.paths) if p.startswith(rel + "/") and p.endswith(".go")
                     and "/" not in p[len(rel) + 1:]), None)
