"""Sandbox isolation (decision 4): container hardening, command policy and result parsing."""

import os
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from app.config import get_settings
from app.core.exceptions import ExecutionError, ValidationError
from app.modules.execution.command_validator import classify, validate_template
from app.modules.execution.docker_executor import DockerSandboxExecutor, container_config
from app.modules.execution.result_collector import collect_junit, parse_junit, summarize_text
from app.modules.execution.schemas import SandboxCommand, SandboxProfile, SandboxRequest

PY = ["pytest*", "python -m pytest*", "ruff check*"]


def request(network="none", task="t1") -> SandboxRequest:
    return SandboxRequest(task_id=task, run_id=f"{task}-run", workspace=f"tasks/{task}/work",
                          profile=SandboxProfile(name="Python", image="codepilot/sandbox-python:1.0", cpu_limit=1.5,
                                                 memory_limit_mb=1024, pids_limit=256, timeout_seconds=60,
                                                 network_policy=network, environment={"FOO": "1"}),
                          commands=[SandboxCommand(command="python -m pytest -q", argv=["python", "-m", "pytest", "-q"])])


def test_container_is_hardened():
    cfg = container_config(request(), ["python", "-m", "pytest"], "/host/exec/run/workspace")
    assert cfg["user"] == "1000:1000" and cfg["privileged"] is False
    assert cfg["read_only"] is True and "/tmp" in cfg["tmpfs"]
    assert cfg["cap_drop"] == ["ALL"] and any("no-new-privileges" in o for o in cfg["security_opt"])
    assert cfg["network_mode"] == "none" and cfg["network_disabled"] is True
    assert cfg["pids_limit"] == 256 and cfg["mem_limit"] == "1024m" and cfg["memswap_limit"] == "1024m"
    assert cfg["nano_cpus"] == 1_500_000_000
    assert cfg["command"] == ["python", "-m", "pytest"]  # argv, never a shell string
    assert list(cfg["volumes"]) == ["/host/exec/run/workspace"]  # only the per-run workspace copy
    assert not any("docker.sock" in v for v in cfg["volumes"])
    assert cfg["environment"]["FOO"] == "1"


def test_network_only_when_profile_allows():
    cfg = container_config(request(network="bridge"), ["npm", "test"], "/w")
    assert cfg["network_mode"] == "bridge" and cfg["network_disabled"] is False


@pytest.mark.parametrize("cmd", ["pytest; rm -rf /", "pytest && curl x", "echo $(id)", "pytest | tee x",
                                 "curl http://evil", "docker ps", "python -m pytest ../../etc", "cat /etc/passwd",
                                 "pytest > /tmp/x", "`id`"])
def test_dangerous_commands_denied(cmd):
    assert classify(cmd, allowed_templates=PY).status == "denied"


def test_allowed_and_approval_classification():
    ok = classify("python -m pytest -q --junitxml=.codepilot/junit.xml", allowed_templates=PY)
    assert ok.status == "allowed" and ok.argv[:3] == ["python", "-m", "pytest"]
    assert classify("make test", allowed_templates=PY).status == "approval"
    assert classify("pip install requests", allowed_templates=PY).status == "denied"
    assert classify("pip install requests", allowed_templates=PY, package_install_policy="approval",
                    network_enabled=False).status == "denied"
    assert classify("pip install requests", allowed_templates=PY, package_install_policy="approval",
                    network_enabled=True).status == "approval"


def test_templates_with_shell_meta_rejected():
    validate_template("python -m pytest*")
    with pytest.raises(ValidationError):
        validate_template("pytest; curl x")


JUNIT = """<?xml version="1.0"?><testsuites><testsuite name="s">
<testcase classname="tests.test_d" name="test_ok" time="0.01"/>
<testcase classname="tests.test_d" name="test_bad" time="0.2"><failure message="assert -50 == 0">trace</failure></testcase>
<testcase classname="tests.test_d" name="test_skip"><skipped message="later"/></testcase>
</testsuite></testsuites>"""


def test_junit_parsing():
    cases = parse_junit(JUNIT)
    assert [c.status for c in cases] == ["passed", "failed", "skipped"]
    assert cases[1].message == "assert -50 == 0" and cases[1].duration_ms == 200


def test_junit_rejects_entity_expansion():
    bomb = '<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "aaaa"><!ENTITY b "&a;&a;&a;">]><testsuite>&b;</testsuite>'
    with pytest.raises(Exception):
        parse_junit(bomb)


def test_text_summary_fallback():
    assert summarize_text("==== 3 passed, 1 failed, 2 skipped in 0.1s ====") == {"passed": 3, "failed": 1, "skipped": 2}
    assert summarize_text("Tests:       1 failed, 4 passed, 5 total") == {"failed": 1, "skipped": 0, "passed": 4}


@pytest.mark.skipif(os.name == "nt" and not os.environ.get("CI_SYMLINKS"), reason="symlinks need privileges on Windows")
def test_report_collection_does_not_follow_symlinks(tmp_path: Path):
    outside = tmp_path / "host"
    outside.mkdir()
    (outside / "secret.xml").write_text(JUNIT)
    ws = tmp_path / "ws"
    ws.mkdir()
    (ws / ".codepilot").symlink_to(outside, target_is_directory=True)
    assert collect_junit(ws / ".codepilot") == []


# --------------------------------------------------------------------------- executor with a mocked Docker API
def _workspace(task: str) -> None:
    work = get_settings().repository_data_dir / "tasks" / task / "work"
    work.mkdir(parents=True, exist_ok=True)
    (work / "test_x.py").write_text("def test_x():\n    assert True\n")


def test_executor_runs_container_and_never_pulls():
    _workspace("t1")
    docker = MagicMock()
    container = docker.containers.create.return_value
    container.wait.return_value = {"StatusCode": 0}
    container.logs.return_value = b"1 passed in 0.01s\nleaked glpat-abcdefghijklmnopqrstu"
    result = DockerSandboxExecutor(docker).execute(request())
    r = result.results[0]
    assert r.status == "passed" and r.passed == 1 and "glpat-abcdefghijklmnopqrstu" not in r.output
    kwargs = docker.containers.create.call_args.kwargs
    assert kwargs["network_mode"] == "none" and kwargs["user"] == "1000:1000"
    container.remove.assert_called_once_with(force=True)
    docker.images.pull.assert_not_called()
    assert not (get_settings().execution_data_dir / "t1-run").exists()  # per-run copy cleaned up


def test_executor_kills_on_timeout():
    _workspace("t1")
    docker = MagicMock()
    container = docker.containers.create.return_value
    container.wait.side_effect = TimeoutError("read timeout")
    container.logs.return_value = b"..."
    r = DockerSandboxExecutor(docker).execute(request()).results[0]
    assert r.status == "timeout" and "timeout" in r.output
    container.kill.assert_called_once()
    container.remove.assert_called_once_with(force=True)


def test_missing_image_is_reported_not_pulled():
    import docker.errors

    _workspace("t1")
    docker_client = MagicMock()
    docker_client.images.get.side_effect = docker.errors.ImageNotFound("nope")
    with pytest.raises(ExecutionError) as exc:
        DockerSandboxExecutor(docker_client).execute(request())
    assert exc.value.code == "sandbox_image_missing"
    docker_client.images.pull.assert_not_called()
    docker_client.containers.create.assert_not_called()


def test_executor_rejects_workspace_outside_data_dir():
    req = request()
    req.workspace = "../../etc"
    docker = MagicMock()
    with pytest.raises(ExecutionError):
        DockerSandboxExecutor(docker).execute(req)
    docker.containers.create.assert_not_called()
