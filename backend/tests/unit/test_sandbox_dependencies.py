"""Project dependencies in sandboxes: dependency step, cache and the package proxy."""

import asyncio
import json
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from app.config import get_settings
from app.core.exceptions import ValidationError
from app.modules.execution import dependency_cache
from app.modules.execution.docker_executor import DockerSandboxExecutor, container_config
from app.modules.execution.package_proxy import Allowlist, PackageProxy, address_refused, split_host_port
from app.modules.execution.package_sources import PackageSources
from app.modules.execution.schemas import DependencySpec, SandboxCommand, SandboxProfile, SandboxRequest

NPM_CI = SandboxCommand(kind="dependencies", command="npm ci --ignore-scripts",
                        argv=["npm", "ci", "--ignore-scripts"])
TEST = SandboxCommand(kind="test", command="npm test", argv=["npm", "test"])


def spec(**kw) -> DependencySpec:
    return DependencySpec(**{"paths": ["node_modules"], "key_files": ["package.json", "package-lock.json"],
                             "cache_scope": "project-1", "allowed_hosts": ["registry.npmjs.org"], **kw})


def request(task="d1", deps: DependencySpec | None = None, commands=None) -> SandboxRequest:
    return SandboxRequest(task_id=task, run_id=f"{task}-run", workspace=f"tasks/{task}/work",
                          profile=SandboxProfile(name="Node.js", image="codepilot/sandbox-node:1.0", cpu_limit=1,
                                                 memory_limit_mb=512, pids_limit=128, timeout_seconds=60),
                          commands=commands if commands is not None else [NPM_CI, TEST],
                          dependencies=deps if deps is not None else spec())


def workspace(task: str, lock: str = '{"lockfileVersion": 3}') -> Path:
    work = get_settings().repository_data_dir / "tasks" / task / "work"
    work.mkdir(parents=True, exist_ok=True)
    (work / "package.json").write_text('{"name": "x", "scripts": {"test": "node --test"}}')
    (work / "package-lock.json").write_text(lock)
    return work


class FakeDocker:
    """Docker API double: a dependency container 'installs' node_modules into the bind-mounted workspace."""

    def __init__(self, install_status=0):
        self.created: list[dict] = []
        self.install_status = install_status
        self.images = MagicMock()

        outer = self

        class Containers:
            def create(self, **cfg):
                outer.created.append(cfg)
                c = MagicMock()
                ws = Path(next(iter(cfg["volumes"])))
                is_install = cfg["command"][:2] == ["npm", "ci"]

                def start():
                    if is_install and outer.install_status == 0:
                        (ws / "node_modules" / "left-pad").mkdir(parents=True, exist_ok=True)
                        (ws / "node_modules" / "left-pad" / "index.js").write_text("module.exports = 1\n")

                c.start.side_effect = start
                c.wait.return_value = {"StatusCode": outer.install_status if is_install else 0}
                c.logs.return_value = b"added 1 package" if is_install else b"1 passed"
                return c

        self.containers = Containers()


@pytest.fixture(autouse=True)
def clean_cache():
    root = get_settings().execution_data_dir / dependency_cache.CACHE_DIR
    import shutil

    shutil.rmtree(root, ignore_errors=True)
    yield
    shutil.rmtree(root, ignore_errors=True)


# --------------------------------------------------------------------------- container configuration
def test_dependency_phase_uses_only_the_dependency_network():
    s = get_settings()
    cfg = container_config(request(), ["npm", "ci"], "/w", phase="dependencies")
    assert cfg["network_mode"] == s.sandbox_dependency_network and cfg["network_disabled"] is False
    env = cfg["environment"]
    assert env["HTTPS_PROXY"] == s.package_proxy_url and env["NO_PROXY"] == ""
    assert env["HOME"] == "/workspace/.codepilot/home" and env["PYTHONUSERBASE"] == "/workspace/.codepilot/python"
    # hardening is identical to the test phase
    assert cfg["read_only"] is True and cfg["cap_drop"] == ["ALL"] and cfg["user"] == "1000:1000"


def test_test_phase_has_no_network_and_no_proxy_but_the_same_layout():
    cfg = container_config(request(), ["npm", "test"], "/w")
    assert cfg["network_mode"] == "none" and cfg["network_disabled"] is True
    assert "HTTPS_PROXY" not in cfg["environment"] and "https_proxy" not in cfg["environment"]
    assert cfg["environment"]["MAVEN_OPTS"] == "-Dmaven.repo.local=/workspace/.codepilot/m2"


def test_without_dependency_step_the_layout_is_unchanged():
    req = request(commands=[TEST])
    req.dependencies = None
    env = container_config(req, ["npm", "test"], "/w")["environment"]
    assert env["HOME"] == "/tmp/home" and "PYTHONUSERBASE" not in env  # derived images (/opt/m2) keep working


def test_mirrors_and_ca_are_configured_for_every_package_manager(tmp_path):
    pem = "-----BEGIN CERTIFICATE-----\nMIIB\n-----END CERTIFICATE-----"
    s = spec(pip_index_url="https://nexus.corp/pypi/simple", npm_registry="https://nexus.corp/npm/",
             maven_mirror_url="https://nexus.corp/maven2?a=1&b=2", nuget_source_url="https://nexus.corp/nuget/v3",
             ca_certificate=pem)
    dependency_cache.prepare_home(tmp_path, s, "http://package-proxy:3128")
    home = tmp_path / ".codepilot" / "home"
    assert "index-url = https://nexus.corp/pypi/simple" in (home / ".config/pip/pip.conf").read_text()
    npmrc = (home / ".npmrc").read_text()
    assert "registry=https://nexus.corp/npm/" in npmrc and "https-proxy=http://package-proxy:3128" in npmrc
    m2 = (home / ".m2/settings.xml").read_text()
    assert "<mirrorOf>*</mirrorOf>" in m2 and "a=1&amp;b=2" in m2 and "<host>package-proxy</host>" in m2
    assert "nexus.corp/nuget/v3" in (home / ".nuget/NuGet/NuGet.Config").read_text()
    assert (tmp_path / ".codepilot" / "ca.pem").read_text().startswith("-----BEGIN CERTIFICATE-----")
    env = dependency_cache.install_env(s, "http://package-proxy:3128")
    assert env["PIP_INDEX_URL"].startswith("https://nexus.corp") and env["NODE_EXTRA_CA_CERTS"].endswith("ca.pem")


# --------------------------------------------------------------------------- executor
def test_install_then_tests_offline_then_reuse_from_cache():
    workspace("d1")
    docker = FakeDocker()
    result = DockerSandboxExecutor(docker).execute(request("d1"))
    assert [r.kind for r in result.results] == ["dependencies", "test"] and result.error is None
    install, test = docker.created
    assert install["network_mode"] == get_settings().sandbox_dependency_network
    assert test["network_mode"] == "none" and test["network_disabled"] is True
    allow = json.loads((get_settings().execution_data_dir / ".package-proxy" / "allowlist.json").read_text())
    assert allow["hosts"] == ["registry.npmjs.org"]

    # second run (e.g. the next fix iteration): restored from the cache, no install container at all
    docker2 = FakeDocker()
    result2 = DockerSandboxExecutor(docker2).execute(request("d1"))
    assert [c["command"][:2] for c in docker2.created] == [["npm", "test"]]
    assert result2.results[0].command == "restore dependencies from cache" and result2.results[0].status == "passed"


def test_changed_lock_file_or_other_project_installs_again():
    workspace("d2")
    DockerSandboxExecutor(FakeDocker()).execute(request("d2"))
    workspace("d2", lock='{"lockfileVersion": 3, "packages": {"x": {}}}')
    docker = FakeDocker()
    DockerSandboxExecutor(docker).execute(request("d2"))
    assert docker.created[0]["command"][:2] == ["npm", "ci"]  # new key
    workspace("d3")
    docker = FakeDocker()
    DockerSandboxExecutor(docker).execute(request("d3", deps=spec(cache_scope="project-2")))
    assert docker.created[0]["command"][:2] == ["npm", "ci"]  # caches are per project


def test_failed_install_stops_before_tests_and_is_not_cached():
    workspace("d4")
    docker = FakeDocker(install_status=1)
    result = DockerSandboxExecutor(docker).execute(request("d4"))
    assert len(docker.created) == 1 and result.results[0].status == "failed"
    assert "tests were not run" in (result.error or "")
    cache = dependency_cache.DependencyCache(get_settings().execution_data_dir / dependency_cache.CACHE_DIR, 100)
    assert cache.entries() == []


def test_cache_can_be_disabled():
    workspace("d5")
    DockerSandboxExecutor(FakeDocker()).execute(request("d5", deps=spec(cache_enabled=False)))
    docker = FakeDocker()
    DockerSandboxExecutor(docker).execute(request("d5", deps=spec(cache_enabled=False)))
    assert docker.created[0]["command"][:2] == ["npm", "ci"]


def test_repository_cannot_plant_its_own_codepilot_dir(tmp_path):
    work = workspace("d6")
    outside = tmp_path / "outside"
    outside.mkdir()
    (work / ".codepilot").symlink_to(outside, target_is_directory=True)
    DockerSandboxExecutor(FakeDocker()).execute(request("d6"))
    assert list(outside.iterdir()) == []  # configuration was written into a fresh directory, not through the link


def test_cache_never_follows_a_symlinked_dependency_path(tmp_path):
    ws = tmp_path / "ws"
    (ws).mkdir()
    secret = tmp_path / "secret"
    secret.mkdir()
    (secret / "key.txt").write_text("s3cr3t")
    (ws / "node_modules").symlink_to(secret, target_is_directory=True)
    cache = dependency_cache.DependencyCache(tmp_path / "cache", 100)
    cache.store("k" * 64, ws, ["node_modules"])
    assert not (tmp_path / "cache" / ("k" * 64) / "data" / "node_modules").exists()


def test_cache_prunes_least_recently_used(tmp_path):
    cache = dependency_cache.DependencyCache(tmp_path / "cache", 1)  # 1 MB
    for i in range(3):
        ws = tmp_path / f"ws{i}"
        (ws / "node_modules").mkdir(parents=True)
        (ws / "node_modules" / "blob").write_bytes(b"x" * 600_000)
        cache.store(f"{i}" * 64, ws, ["node_modules"])
    assert [p.name[0] for _, _, p in cache.entries()] == ["2"]


@pytest.mark.parametrize("bad", ["/etc", "../x", ".git/hooks", ".codepilot", ".", ""])
def test_dependency_paths_stay_inside_the_workspace(bad):
    with pytest.raises(ValidationError):
        dependency_cache.validate_dependency_path(bad)


def test_key_files_match_nested_manifests(tmp_path):
    (tmp_path / "a").mkdir()
    (tmp_path / "a" / "pom.xml").write_text("<project/>")
    (tmp_path / "pom.xml").write_text("<project/>")
    (tmp_path / "node_modules").mkdir()
    (tmp_path / "node_modules" / "pom.xml").write_text("ignored")
    assert dependency_cache._key_files(tmp_path, ["pom.xml"]) == ["pom.xml", "a/pom.xml"]


# --------------------------------------------------------------------------- package sources
def test_package_sources_validation_and_effective_hosts():
    s = PackageSources(allowed_hosts=["PyPI.org", " ", "*.corp.example"], npm_registry="https://npm.corp:8443/r/")
    assert s.effective_hosts() == ["pypi.org", "*.corp.example", "npm.corp:8443"]
    assert PackageSources().enabled is False  # no runtime internet unless explicitly configured
    with pytest.raises(ValueError):
        PackageSources(allowed_hosts=["evil.com/path"])
    with pytest.raises(ValueError):
        PackageSources(pip_index_url="https://user:pw@nexus/simple")
    with pytest.raises(ValueError):
        PackageSources(pip_index_url="ftp://nexus/simple")


# --------------------------------------------------------------------------- package proxy
def test_allowlist_rules(tmp_path):
    f = tmp_path / "allow.json"
    f.write_text(json.dumps({"hosts": ["pypi.org", "*.corp.example", "nexus.lan:8081"]}))
    a = Allowlist(f)
    a.refresh()
    assert a.allows("pypi.org", 443) and a.allows("PYPI.org.", 80)
    assert not a.allows("pypi.org", 22) and not a.allows("evilpypi.org", 443) and not a.allows("pypi.org.evil", 443)
    assert a.allows("repo.corp.example", 443) and not a.allows("corp.example", 443)
    assert a.allows("nexus.lan", 8081) and not a.allows("nexus.lan", 443)


@pytest.mark.parametrize("ip", ["127.0.0.1", "169.254.169.254", "::1", "0.0.0.0", "::ffff:127.0.0.1", "224.0.0.1"])  # noqa: S104
def test_refused_addresses(ip):
    assert address_refused(ip)


def test_private_mirror_addresses_are_allowed():
    assert not address_refused("10.1.2.3") and not address_refused("192.168.1.10")


def test_split_host_port():
    assert split_host_port("pypi.org:443", 443) == ("pypi.org", 443)
    assert split_host_port("[::1]:8080", 443) == ("::1", 8080)
    with pytest.raises(ValueError):
        split_host_port("pypi.org:99999", 443)


async def _echo_server():
    async def handle(r, w):
        data = await r.read(100)
        w.write(b"echo:" + data)
        await w.drain()
        w.close()

    return await asyncio.start_server(handle, "127.0.0.1", 0)


async def _through_proxy(proxy: PackageProxy, request_bytes: bytes, payload: bytes = b"") -> bytes:
    server = await asyncio.start_server(proxy.handle, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    async with server:
        r, w = await asyncio.open_connection("127.0.0.1", port)
        w.write(request_bytes)
        await w.drain()
        head = await asyncio.wait_for(r.readuntil(b"\r\n\r\n"), 5)
        if b" 200 " in head and payload:
            w.write(payload)
            await w.drain()
        rest = await asyncio.wait_for(r.read(1000), 5)
        w.close()
        return head + rest


async def test_proxy_tunnels_to_allowed_hosts_only():
    echo = await _echo_server()
    eport = echo.sockets[0].getsockname()[1]
    async with echo:
        allow = Allowlist(None, [f"localhost:{eport}"])
        lenient = PackageProxy(allow, refuse=lambda ip: False)  # the echo server lives on loopback
        out = await _through_proxy(lenient, f"CONNECT localhost:{eport} HTTP/1.1\r\n\r\n".encode(), b"ping")
        assert out.startswith(b"HTTP/1.1 200") and out.endswith(b"echo:ping")

        denied = await _through_proxy(lenient, b"CONNECT evil.example:443 HTTP/1.1\r\n\r\n")
        assert denied.startswith(b"HTTP/1.1 403") and b"not an allowed package source" in denied
        assert lenient.stats == {"allowed": 1, "denied": 1}

        # default rules: even an allow-listed name may not resolve to loopback / metadata addresses
        strict = PackageProxy(allow)
        refused = await _through_proxy(strict, f"CONNECT localhost:{eport} HTTP/1.1\r\n\r\n".encode())
        assert refused.startswith(b"HTTP/1.1 403") and b"refused address" in refused


async def test_proxy_forwards_plain_http_and_rejects_origin_form():
    received = {}

    async def handle(r, w):
        received["head"] = await r.readuntil(b"\r\n\r\n")
        w.write(b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\nok")
        await w.drain()
        w.close()

    origin = await asyncio.start_server(handle, "127.0.0.1", 0)
    oport = origin.sockets[0].getsockname()[1]
    async with origin:
        proxy = PackageProxy(Allowlist(None, [f"localhost:{oport}"]), refuse=lambda ip: False)
        out = await _through_proxy(proxy, (f"GET http://localhost:{oport}/simple/x/ HTTP/1.1\r\nHost: localhost\r\n"
                                           "Proxy-Authorization: Basic abc\r\n\r\n").encode())
        assert out.startswith(b"HTTP/1.1 200 OK") and out.endswith(b"ok")
        assert received["head"].startswith(b"GET /simple/x/ HTTP/1.1") and b"Proxy-Authorization" not in received["head"]
        bad = await _through_proxy(proxy, b"GET /simple/ HTTP/1.1\r\n\r\n")
        assert bad.startswith(b"HTTP/1.1 400")
