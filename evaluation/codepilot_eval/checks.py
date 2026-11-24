"""Runs a scenario's test commands and reports per-test results.

Commands come from scenario.yaml (curated) but execute code written by the model under evaluation. The default
``LocalRunner`` runs them as local processes with a timeout - use it on a developer machine or CI runner, not on
a server holding secrets. ``DockerRunner`` runs them in the CodePilot sandbox images (no network, read-only root,
non-root, resource limits) and should be preferred wherever Docker is available.
"""

import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET  # noqa: S405 - parses reports produced by our own test run
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class TestOutcome:
    __test__ = False
    command: str
    exit_code: int | None
    passed: bool
    duration_s: float
    cases: dict[str, str] = field(default_factory=dict)  # test id -> passed | failed | error | skipped
    output: str = ""

    @property
    def failed_cases(self) -> list[str]:
        return sorted(k for k, v in self.cases.items() if v in ("failed", "error"))


def _python_junit(path: Path) -> dict[str, str]:
    if not path.is_file():
        return {}
    cases = {}
    for tc in ET.parse(path).getroot().iter("testcase"):  # noqa: S314
        name = f"{tc.get('classname', '')}::{tc.get('name', '')}"
        status = "passed"
        for child in tc:
            if child.tag in ("failure", "error"):
                status = "failed" if child.tag == "failure" else "error"
            elif child.tag == "skipped":
                status = "skipped"
        cases[name] = status
    return cases


_TAP = re.compile(r"^\s*(not ok|ok) \d+ - (.+?)(?:\s+#\s*(SKIP|TODO).*)?$")


def _node_tap(output: str) -> dict[str, str]:
    cases = {}
    for line in output.splitlines():
        m = _TAP.match(line)
        if m:
            cases[m.group(2).strip()] = "skipped" if m.group(3) else ("passed" if m.group(1) == "ok" else "failed")
    return cases


class LocalRunner:
    name = "local"

    def __init__(self, timeout: int = 300) -> None:
        self.timeout = timeout

    def argv(self, command: str, report: Path) -> list[str]:
        argv = shlex.split(command)
        if argv[0] == "python":
            argv = [sys.executable, *argv[1:]]
            if "pytest" in argv:
                argv.append(f"--junitxml={report}")
        elif argv[0] in ("node", "npm", "npx"):
            exe = shutil.which(argv[0])
            if not exe:
                raise RuntimeError(f"{argv[0]} not found on PATH")
            argv = [exe, *argv[1:]]
            if argv[1:2] == ["--test"]:
                argv.insert(2, "--test-reporter=tap")
        return argv

    def run(self, workdir: Path, command: str) -> TestOutcome:
        with tempfile.TemporaryDirectory(prefix="cp-eval-report-") as tmp:
            report = Path(tmp) / "junit.xml"
            argv = self.argv(command, report)
            env = {k: v for k, v in os.environ.items() if not k.endswith(("_KEY", "_TOKEN", "_SECRET", "PASSWORD"))}
            env.update({"PYTHONDONTWRITEBYTECODE": "1", "PYTHONHASHSEED": "0", "NO_COLOR": "1"})
            start = time.monotonic()
            try:
                proc = subprocess.run(argv, cwd=workdir, capture_output=True, text=True, timeout=self.timeout,
                                      env=env, encoding="utf-8", errors="replace")
                code, output = proc.returncode, (proc.stdout or "") + (proc.stderr or "")
            except subprocess.TimeoutExpired as exc:
                code, output = None, f"{exc.stdout or ''}\n[timeout after {self.timeout}s]"
            cases = _python_junit(report) if argv[0] == sys.executable else _node_tap(output)
        return TestOutcome(command=command, exit_code=code, passed=code == 0, duration_s=time.monotonic() - start,
                           cases=cases, output=output[-20_000:])


class DockerRunner(LocalRunner):
    """Same commands inside the CodePilot sandbox images (python / node)."""

    name = "docker"
    IMAGES = {"python": "codepilot/sandbox-python:1.0", "node": "codepilot/sandbox-node:1.0",
              "npm": "codepilot/sandbox-node:1.0"}

    def run(self, workdir: Path, command: str) -> TestOutcome:
        argv = shlex.split(command)
        image = self.IMAGES.get(argv[0])
        if image is None:
            raise RuntimeError(f"no sandbox image for {argv[0]}")
        if argv[0] == "python" and "pytest" in argv:
            argv.append("--junitxml=/workspace/.codepilot/junit.xml")
        if argv[0] == "node" and argv[1:2] == ["--test"]:
            argv.insert(2, "--test-reporter=tap")
        (workdir / ".codepilot").mkdir(exist_ok=True)
        docker = ["docker", "run", "--rm", "--network", "none", "--read-only", "--tmpfs", "/tmp", "--cap-drop", "ALL",
                  "--security-opt", "no-new-privileges", "--pids-limit", "256", "--memory", "1g", "--cpus", "1",
                  "--user", "1000:1000", "-v", f"{workdir.resolve()}:/workspace", "-w", "/workspace", image, *argv]
        start = time.monotonic()
        try:
            proc = subprocess.run(docker, capture_output=True, text=True, timeout=self.timeout, encoding="utf-8",
                                  errors="replace")
            code, output = proc.returncode, (proc.stdout or "") + (proc.stderr or "")
        except subprocess.TimeoutExpired:
            code, output = None, f"[timeout after {self.timeout}s]"
        cases = _python_junit(workdir / ".codepilot" / "junit.xml") if argv[0] == "python" else _node_tap(output)
        return TestOutcome(command=command, exit_code=code, passed=code == 0, duration_s=time.monotonic() - start,
                           cases=cases, output=output[-20_000:])


def make_runner(kind: str, timeout: int = 300) -> LocalRunner:
    return {"local": LocalRunner, "docker": DockerRunner}[kind](timeout)
