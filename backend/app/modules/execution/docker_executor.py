"""Runs validated commands in hardened, throw-away Docker containers.

This module is imported ONLY by the sandbox worker (the only service with Docker API access, through a
socket proxy). The API and workflow workers never execute repository code.

Every container: non-root, no capabilities, no-new-privileges, read-only root FS, tmpfs scratch,
CPU/memory/PID limits, wall-clock timeout, network disabled unless the profile explicitly allows it,
no Docker socket, no host mounts other than a per-run copy of the workspace.
"""

import logging
import shutil
import time
from pathlib import Path
from typing import Any

from app.config import get_settings
from app.core.exceptions import ExecutionError
from app.core.redaction import redact_text
from app.modules.execution.result_collector import collect_junit, totals
from app.modules.execution.schemas import CommandResult, SandboxRequest, SandboxResult

log = logging.getLogger(__name__)
MAX_OUTPUT = 200_000
SANDBOX_UID = "1000:1000"
REPORT_DIR = ".codepilot"


def container_config(req: SandboxRequest, argv: list[str], host_workspace: str) -> dict[str, Any]:
    p = req.profile
    network = p.network_policy == "bridge"
    return {
        "image": p.image,
        "command": argv,
        "user": SANDBOX_UID,
        "working_dir": "/workspace",
        "environment": {**p.environment, "HOME": "/tmp/home", "CI": "true", "PYTHONDONTWRITEBYTECODE": "1",
                        "NPM_CONFIG_CACHE": "/tmp/npm", "XDG_CACHE_HOME": "/tmp/cache"},
        "volumes": {host_workspace: {"bind": "/workspace", "mode": "rw"}},
        "tmpfs": {"/tmp": "rw,nosuid,nodev,size=512m"},
        "read_only": True,
        "network_disabled": not network,
        "network_mode": "bridge" if network else "none",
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
        (dest / REPORT_DIR).mkdir(exist_ok=True)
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
        try:
            for cmd in req.commands:
                results.append(self._run_one(req, cmd.kind, cmd.command, cmd.argv, workspace, host_workspace))
        finally:
            shutil.rmtree(workspace.parent, ignore_errors=True)
        return SandboxResult(run_id=req.run_id, results=results)

    def _run_one(self, req: SandboxRequest, kind: str, command: str, argv: list[str], workspace: Path,
                 host_workspace: str) -> CommandResult:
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
        container = self.docker.containers.create(**container_config(req, argv, host_workspace))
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
