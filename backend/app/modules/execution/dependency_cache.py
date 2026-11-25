"""Project dependencies inside sandboxes: per-run configuration and the dependency cache (sandbox worker only).

A sandbox run with a dependency specification works like this:

1. ``prepare_home`` writes package-manager configuration into ``/workspace/.codepilot/home`` (pip, npm, Maven,
   Gradle, NuGet): registry mirrors, the package proxy and an optional CA certificate.
2. If the cache has an entry for the run's key, the dependency ``paths`` are copied into the workspace.
   Otherwise the dependency commands run on the dependency network (only the package proxy is reachable), and
   the paths are stored in the cache.
3. The tests run with no network, finding the dependencies through the same layout (``layout_env``).

The key covers the project, the image, the dependency commands, the cached paths, the package sources and the
content of the key files (manifests and lock files), so a changed ``requirements.txt`` or ``package-lock.json``
installs again. Entries are scoped per project so one repository can never influence another's dependencies, and
they are copied (never hard-linked) so a test run cannot alter a cache entry.
"""

import fnmatch
import hashlib
import json
import logging
import os
import shutil
import time
import uuid
from pathlib import Path, PurePosixPath
from urllib.parse import urlsplit
from xml.sax.saxutils import escape

from app.core.exceptions import ValidationError
from app.modules.execution.schemas import DependencySpec, SandboxRequest

log = logging.getLogger(__name__)
CACHE_DIR = ".dependency-cache"
PROXY_DIR = ".package-proxy"
ALLOWLIST_FILE = "allowlist.json"
WS = "/workspace/.codepilot"
SKIP_DIRS = {".git", "node_modules", ".codepilot", ".venv", "venv", "__pycache__", "target", "bin", "obj", "dist",
             "build"}
MAX_KEY_FILES = 2000


def validate_dependency_path(path: str) -> str:
    """Workspace-relative path that the dependency step produces (``node_modules``, ``.codepilot/python``)."""
    p = (path or "").strip().replace("\\", "/").rstrip("/")
    pure = PurePosixPath(p)
    if not p or pure.is_absolute() or ".." in pure.parts or p in (".", ".codepilot") or pure.parts[0] == ".git":
        raise ValidationError(f"Dependency paths must be relative paths inside the workspace: {path!r}")
    return p


def layout_env() -> dict[str, str]:
    """Where package managers keep dependencies, in both phases (so tests find what the install step put there)."""
    return {
        "HOME": f"{WS}/home",
        "DOTNET_CLI_HOME": f"{WS}/home",
        "PYTHONUSERBASE": f"{WS}/python",       # pip install --user; on sys.path automatically
        "NUGET_PACKAGES": f"{WS}/nuget",
        "MAVEN_OPTS": f"-Dmaven.repo.local={WS}/m2",
        "MAVEN_ARGS": f"-s {WS}/home/.m2/settings.xml",
        "GRADLE_USER_HOME": f"{WS}/gradle",
    }


def install_env(spec: DependencySpec, proxy_url: str) -> dict[str, str]:
    """Extra environment of the dependency step: the package proxy, mirrors, disk-backed scratch space."""
    env = {"HTTP_PROXY": proxy_url, "HTTPS_PROXY": proxy_url, "http_proxy": proxy_url, "https_proxy": proxy_url,
           "NO_PROXY": "", "no_proxy": "", "TMPDIR": f"{WS}/scratch", "NPM_CONFIG_CACHE": f"{WS}/scratch/npm",
           "PIP_NO_CACHE_DIR": "1", "PIP_DISABLE_PIP_VERSION_CHECK": "1"}
    if spec.pip_index_url:
        env["PIP_INDEX_URL"] = spec.pip_index_url
    if spec.npm_registry:
        env["npm_config_registry"] = spec.npm_registry
    if spec.ca_certificate:
        env["PIP_CERT"] = f"{WS}/ca.pem"
        env["NODE_EXTRA_CA_CERTS"] = f"{WS}/ca.pem"
    return env


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def prepare_home(workspace: Path, spec: DependencySpec, proxy_url: str) -> None:
    root = workspace / ".codepilot"
    proxy = urlsplit(proxy_url)
    host, port = proxy.hostname or "package-proxy", proxy.port or 3128
    home = root / "home"
    if spec.ca_certificate:
        _write(root / "ca.pem", spec.ca_certificate.strip() + "\n")
    pip = ["[global]", "disable-pip-version-check = true"]
    if spec.pip_index_url:
        pip.append(f"index-url = {spec.pip_index_url}")
    if spec.ca_certificate:
        pip.append(f"cert = {WS}/ca.pem")
    _write(home / ".config" / "pip" / "pip.conf", "\n".join(pip) + "\n")
    npm = [f"proxy={proxy_url}", f"https-proxy={proxy_url}", "audit=false", "fund=false", "update-notifier=false"]
    if spec.npm_registry:
        npm.insert(0, f"registry={spec.npm_registry}")
    _write(home / ".npmrc", "\n".join(npm) + "\n")
    mirror = ""
    if spec.maven_mirror_url:
        mirror = (f"<mirrors><mirror><id>codepilot-mirror</id><mirrorOf>*</mirrorOf>"
                  f"<url>{escape(spec.maven_mirror_url)}</url></mirror></mirrors>")
    proxies = "".join(f"<proxy><id>codepilot-{s}</id><active>true</active><protocol>{s}</protocol>"
                      f"<host>{escape(host)}</host><port>{port}</port></proxy>" for s in ("http", "https"))
    _write(home / ".m2" / "settings.xml",
           f'<?xml version="1.0" encoding="UTF-8"?>\n<settings><proxies>{proxies}</proxies>{mirror}</settings>\n')
    _write(root / "gradle" / "gradle.properties",
           "".join(f"systemProp.{s}.proxyHost={host}\nsystemProp.{s}.proxyPort={port}\n" for s in ("http", "https")))
    if spec.nuget_source_url:
        _write(home / ".nuget" / "NuGet" / "NuGet.Config",
               '<?xml version="1.0" encoding="utf-8"?>\n<configuration><packageSources><clear />'
               f'<add key="codepilot-mirror" value="{escape(spec.nuget_source_url)}" />'
               "</packageSources></configuration>\n")
    (root / "scratch").mkdir(exist_ok=True)


def clean_install_scratch(workspace: Path) -> None:
    shutil.rmtree(workspace / ".codepilot" / "scratch", ignore_errors=True)


def _key_files(workspace: Path, patterns: list[str]) -> list[str]:
    found: list[str] = []
    for dirpath, dirnames, filenames in os.walk(workspace):
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS and not os.path.islink(os.path.join(dirpath, d)))
        rel_dir = Path(dirpath).relative_to(workspace).as_posix()
        for name in sorted(filenames):
            rel = name if rel_dir == "." else f"{rel_dir}/{name}"
            # "pom.xml" / "**/pom.xml" match at any depth; "sub/pom.xml" matches that path.
            if any(fnmatch.fnmatch(rel, p) or ("/" not in p.removeprefix("**/")
                                               and fnmatch.fnmatch(name, p.removeprefix("**/"))) for p in patterns):
                if not os.path.islink(os.path.join(dirpath, name)):
                    found.append(rel)
            if len(found) >= MAX_KEY_FILES:
                return found
    return found


def cache_key(req: SandboxRequest, workspace: Path) -> str:
    spec = req.dependencies
    assert spec is not None
    files = {}
    for rel in _key_files(workspace, spec.key_files):
        files[rel] = hashlib.sha256((workspace / rel).read_bytes()).hexdigest()
    doc = {
        "v": 1, "scope": spec.cache_scope, "image": req.profile.image, "environment": req.profile.environment,
        "commands": [c.command for c in req.commands if c.kind == "dependencies"], "paths": spec.paths,
        "sources": [spec.pip_index_url, spec.npm_registry, spec.maven_mirror_url, spec.nuget_source_url,
                    hashlib.sha256((spec.ca_certificate or "").encode()).hexdigest()],
        "files": files,
    }
    return hashlib.sha256(json.dumps(doc, sort_keys=True).encode()).hexdigest()


def write_allowlist(execution_dir: Path, hosts: list[str]) -> None:
    """Hand the allow-list to the package proxy (shared, read-only for the proxy)."""
    d = execution_dir / PROXY_DIR
    d.mkdir(parents=True, exist_ok=True)
    tmp = d / f".{ALLOWLIST_FILE}.{uuid.uuid4().hex}"
    tmp.write_text(json.dumps({"hosts": hosts, "updated": time.time()}), encoding="utf-8")
    os.replace(tmp, d / ALLOWLIST_FILE)


def _inside(workspace: Path, rel: str) -> Path | None:
    """The path, if it exists and neither it nor any parent inside the workspace is a symlink."""
    cur = workspace
    for part in PurePosixPath(validate_dependency_path(rel)).parts:
        cur = cur / part
        if cur.is_symlink():
            return None
    return cur if cur.exists() else None


def _size(path: Path) -> int:
    total = 0
    for dirpath, _dirs, files in os.walk(path):
        for f in files:
            try:
                total += os.lstat(os.path.join(dirpath, f)).st_size
            except OSError:
                pass
    return total


def _copy(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    if src.is_dir():
        shutil.copytree(src, dst, symlinks=True)
    else:
        shutil.copy2(src, dst, follow_symlinks=False)


class DependencyCache:
    def __init__(self, root: Path, max_mb: int) -> None:
        self.root = root
        self.max_bytes = max_mb * 1024 * 1024

    def restore(self, key: str, workspace: Path, paths: list[str]) -> bool:
        entry = self.root / key
        meta = entry / "meta.json"
        if not meta.is_file():
            return False
        try:
            for rel in paths:
                src = entry / "data" / validate_dependency_path(rel)
                if not src.exists():
                    continue
                dst = workspace / rel
                if dst.is_symlink() or dst.is_file():
                    dst.unlink()
                elif dst.is_dir():
                    shutil.rmtree(dst)
                _copy(src, dst)
            os.utime(meta)
            return True
        except OSError:
            log.warning("Dependency cache entry %s could not be restored; installing again", key[:12], exc_info=True)
            for rel in paths:
                shutil.rmtree(workspace / rel, ignore_errors=True)
            return False

    def store(self, key: str, workspace: Path, paths: list[str]) -> None:
        entry = self.root / key
        if (entry / "meta.json").is_file():
            return
        self.root.mkdir(parents=True, exist_ok=True)
        tmp = self.root / f".tmp-{key[:16]}-{uuid.uuid4().hex[:8]}"
        try:
            stored = []
            for rel in paths:
                src = _inside(workspace, rel)
                if src is None:
                    continue
                _copy(src, tmp / "data" / rel)
                stored.append(rel)
            (tmp / "data").mkdir(parents=True, exist_ok=True)
            size = _size(tmp)
            (tmp / "meta.json").write_text(json.dumps({"paths": stored, "size": size, "created": time.time()}))
            try:
                os.rename(tmp, entry)
            except OSError:  # stored concurrently by another run
                return
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        self.prune()

    def entries(self) -> list[tuple[float, int, Path]]:
        out = []
        if not self.root.is_dir():
            return out
        for e in self.root.iterdir():
            meta = e / "meta.json"
            if e.name.startswith(".") or not meta.is_file():
                continue
            try:
                out.append((meta.stat().st_mtime, int(json.loads(meta.read_text()).get("size", 0)), e))
            except (OSError, ValueError):
                continue
        return sorted(out)

    def prune(self) -> None:
        entries = self.entries()
        total = sum(s for _, s, _ in entries)
        for _, size, path in entries:
            if total <= self.max_bytes:
                break
            shutil.rmtree(path, ignore_errors=True)
            total -= size
