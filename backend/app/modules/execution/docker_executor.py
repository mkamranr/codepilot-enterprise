"""Runs validated commands in hardened, throw-away Docker containers.

This module is imported ONLY by the sandbox worker (the only service with Docker API access, through a
socket proxy). The API and workflow workers never execute repository code.

Every container: non-root, no capabilities, no-new-privileges, read-only root FS, tmpfs scratch,
CPU/memory/PID limits, wall-clock timeout, network disabled unless the profile explicitly allows it,
no Docker socket, no host mounts other than a per-run copy of the workspace.

Dependency step (optional, see ``dependency_cache.py``): commands of kind ``dependencies`` run first in a container
attached only to the internal dependency network, where the one reachable service is the package proxy (an
allow-list of registries or internal mirrors). Their output is cached; the tests then run with no network.
"""

import logging
import shutil
import time
from pathlib import Path
from typing import Any

from app.config import get_settings
from app.core.exceptions import ExecutionError
from app.core.redaction import redact_text
from app.modules.execution import dependency_cache
from app.modules.execution.result_collector import collect_junit, totals
from app.modules.execution.schemas import CommandResult, SandboxCommand, SandboxRequest, SandboxResult

log = logging.getLogger(__name__)
MAX_OUTPUT = 200_000
SANDBOX_UID = "1000:1000"
REPORT_DIR = ".codepilot"


def container_config(req: SandboxRequest, argv: list[str], host_workspace: str,
                     phase: str = "test") -> dict[str, Any]:
    """``phase``: ``test`` (profile network policy, normally none) or ``dependencies`` (dependency network only)."""
    p = req.profile
    env = {**p.environment, "HOME": "/tmp/home", "CI": "true", "PYTHONDONTWRITEBYTECODE": "1",
           "NPM_CONFIG_CACHE": "/tmp/npm", "XDG_CACHE_HOME": "/tmp/cache"}
    if req.dependencies is not None:
        env.update(dependency_cache.layout_env())
    if phase == "dependencies":
        if req.dependencies is None:
            raise ExecutionError("Dependency commands need a dependency specification.")
        settings = get_settings()
        env.update(dependency_cache.install_env(req.dependencies, settings.package_proxy_url))
        network_mode, network_disabled = settings.sandbox_dependency_network, False
    elif p.network_policy == "bridge":
        network_mode, network_disabled = "bridge", False
    else:
        network_mode, network_disabled = "none", True
    return {
        "image": p.image,
        "command": argv,
        "user": SANDBOX_UID,
        "working_dir": "/workspace",
        "environment": env,
        "volumes": {host_workspace: {"bind": "/workspace", "mode": "rw"}},
        "tmpfs": {"/tmp": "rw,nosuid,nodev,size=512m"},
        "read_only": True,
        "network_disabled": network_disabled,
        "network_mode": network_mode,
        "cap_drop": ["ALL"],
        "security_opt": ["no-new-privileges:true"],
        "pids_limit": p.pids_limit,
        "mem_limit": f"{p.memory_limit_mb}m",
        "memswap_limit": f"{p.memory_limit_mb}m",
        "nano_cpus": int(p.cpu_limit * 1_000_000_000),
        "ipc_mode": "private",
        "privileged": False,
        "labels": {"codepilot.task_id": req.task_id, "codepilot.run_id": req.run_id, "codepilot.sandbox": "true"},
        "detach": True,
        "stdin_open": False,
        "tty": False,
    }


class DockerSandboxExecutor:
    def __init__(self, docker_client=None) -> None:
        if docker_client is None:
            import docker

            docker_client = docker.from_env()  # DOCKER_HOST points at the restricted socket proxy
        self.docker = docker_client
        self.settings = get_settings()

    def _prepare_workspace(self, req: SandboxRequest) -> tuple[Path, str]:
        src = (self.settings.repository_data_dir / req.workspace).resolve()
        if not src.is_relative_to(self.settings.repository_data_dir.resolve()) or not src.is_dir():
            raise ExecutionError("Workspace not found.", code="workspace_missing")
        run_dir = (self.settings.execution_data_dir / req.run_id).resolve()
        dest = run_dir / "workspace"
        if dest.exists():
            shutil.rmtree(dest)
        shutil.copytree(src, dest, symlinks=True, ignore=shutil.ignore_patterns(".git"))
        reserved = dest / REPORT_DIR  # ours: never trust a .codepilot shipped by the repository (may be a symlink)
        if reserved.is_symlink() or reserved.is_file():
            reserved.unlink()
        elif reserved.is_dir():
            shutil.rmtree(reserved)
        reserved.mkdir()
        host_root = self.settings.execution_data_host_dir or str(self.settings.execution_data_dir)
        return dest, f"{host_root.rstrip('/')}/{req.run_id}/workspace"

    def _ensure_image(self, image: str) -> None:
        import docker.errors

        try:
            self.docker.images.get(image)
        except docker.errors.ImageNotFound as exc:
            # Never pull automatically (air-gapped deployments must preload images).
            raise ExecutionError(f"Execution image '{image}' is not available locally. Preload it on the sandbox "
                                 "host.", code="sandbox_image_missing") from exc

    def execute(self, req: SandboxRequest) -> SandboxResult:
        self._ensure_image(req.profile.image)
        workspace, host_workspace = self._prepare_workspace(req)
        results: list[CommandResult] = []
        deps = [c for c in req.commands if c.kind == "dependencies"]
        others = [c for c in req.commands if c.kind != "dependencies"]
        try:
            if req.dependencies is not None:
                dependency_cache.prepare_home(workspace, req.dependencies, self.settings.package_proxy_url)
                if deps:
                    failure = self._dependencies(req, deps, workspace, host_workspace, results)
                    if failure:
                        return SandboxResult(run_id=req.run_id, results=results, error=failure)
            elif deps:
                raise ExecutionError("Dependency commands need a dependency specification.")
            for cmd in others:
                results.append(self._run_one(req, cmd.kind, cmd.command, cmd.argv, workspace, host_workspace))
        finally:
            shutil.rmtree(workspace.parent, ignore_errors=True)
        return SandboxResult(run_id=req.run_id, results=results)

    def _dependencies(self, req: SandboxRequest, deps: list[SandboxCommand], workspace: Path, host_workspace: str,
                      results: list[CommandResult]) -> str | None:
        """Restore from the cache or install; returns an error message when installation failed."""
        spec = req.dependencies
        assert spec is not None
        cache = dependency_cache.DependencyCache(self.settings.execution_data_dir / dependency_cache.CACHE_DIR,
                                                 self.settings.sandbox_dependency_cache_max_mb)
        key = dependency_cache.cache_key(req, workspace)
        start = time.monotonic()
        if spec.cache_enabled and cache.restore(key, workspace, spec.paths):
            results.append(CommandResult(
                command="restore dependencies from cache", kind="dependencies", status="passed", exit_code=0,
                duration_ms=int((time.monotonic() - start) * 1000),
                output=f"[codepilot] Restored {', '.join(spec.paths)} from the dependency cache (key {key[:12]})."))
            return None
        dependency_cache.write_allowlist(self.settings.execution_data_dir, spec.allowed_hosts)
        for cmd in deps:
            r = self._run_one(req, cmd.kind, cmd.command, cmd.argv, workspace, host_workspace, phase="dependencies")
            results.append(r)
            if r.status != "passed":
                return f"Dependency installation failed ({cmd.command}); tests were not run."
        dependency_cache.clean_install_scratch(workspace)
        if spec.cache_enabled:
            try:
                cache.store(key, workspace, spec.paths)
            except OSError:
                log.warning("Could not store dependencies in the cache", exc_info=True)
        return None

    def _run_one(self, req: SandboxRequest, kind: str, command: str, argv: list[str], workspace: Path,
                 host_workspace: str, phase: str = "test") -> CommandResult:
        report_dir = workspace / REPORT_DIR
        # A previous command may have replaced the report dir with a symlink to a host path: reset it.
        if report_dir.is_symlink() or not report_dir.is_dir():
            if report_dir.is_symlink() or report_dir.is_file():
                report_dir.unlink()
            elif report_dir.exists():
                shutil.rmtree(report_dir)
            report_dir.mkdir()
        for old in report_dir.glob("*.xml"):
            if old.is_symlink() or old.is_file():
                old.unlink()
        start = time.monotonic()
        container = self.docker.containers.create(**container_config(req, argv, host_workspace, phase))
        status, exit_code = "error", None
        try:
            container.start()
            try:
                result = container.wait(timeout=req.profile.timeout_seconds)
                exit_code = int(result.get("StatusCode", -1))
                status = "passed" if exit_code == 0 else "failed"
            except Exception:  # requests ReadTimeout / ConnectionError -> wall-clock timeout
                status = "timeout"
                try:
                    container.kill()
                except Exception:
                    log.warning("Failed to kill timed-out sandbox container")
            raw = container.logs(stdout=True, stderr=True, tail=5000)
            output = raw.decode("utf-8", errors="replace") if isinstance(raw, bytes | bytearray) else str(raw)
        finally:
            try:
                container.remove(force=True)
            except Exception:
                log.warning("Failed to remove sandbox container")
        if status == "timeout":
            output += f"\n[codepilot] Command exceeded the {req.profile.timeout_seconds}s timeout and was killed."
        output = redact_text(output[-MAX_OUTPUT:])
        cases = collect_junit(report_dir)
        t = totals(cases, output)
        return CommandResult(command=command, kind=kind, status=status, exit_code=exit_code,
                             duration_ms=int((time.monotonic() - start) * 1000), output=output,
                             total=t["passed"] + t["failed"] + t["skipped"], passed=t["passed"], failed=t["failed"],
                             skipped=t["skipped"], cases=cases)
