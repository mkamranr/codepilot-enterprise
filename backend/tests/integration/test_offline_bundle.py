"""Air-gapped installation: image list, compose override and the installer (run against a stub ``docker``)."""

import gzip
import hashlib
import io
import os
import re
import shutil
import subprocess
import tarfile
from pathlib import Path

import pytest
import yaml

REPO = Path(__file__).resolve().parents[3]
BASH = shutil.which("bash")
needs_bash = pytest.mark.skipif(BASH is None, reason="bash not available")


def _defaults(text: str) -> str:
    return re.sub(r"\$\{[A-Z_]+:-([^}]*)\}", r"\1", text)


def _compose() -> dict:
    return yaml.safe_load((REPO / "docker-compose.yml").read_text(encoding="utf-8"))


def _image_list(*args: str, version: str = "9.9.9") -> list[str]:
    out = subprocess.run([BASH, str(REPO / "scripts/offline/images.sh"), *args], capture_output=True, text=True,
                         check=True, env={**os.environ, "CODEPILOT_VERSION": version})
    return out.stdout.split()


@needs_bash
def test_image_list_covers_every_compose_service_and_sandbox():
    images = set(_image_list(version=(REPO / "VERSION").read_text().strip()))  # compose defaults track VERSION
    for name, svc in _compose()["services"].items():
        assert _defaults(svc["image"]) in images, f"{name}: {svc['image']} missing from infrastructure/offline"
    seeds = yaml.safe_load((REPO / "backend/app/seeds/defaults.yaml").read_text(encoding="utf-8"))
    for profile in seeds["execution_profiles"]:
        assert profile["image"] in images, profile["image"]
    external = _image_list("--external")
    assert external and not any(i.startswith("codepilot/") for i in external)


def test_offline_override_never_pulls_any_service():
    override = yaml.safe_load((REPO / "docker-compose.offline.yml").read_text(encoding="utf-8"))["services"]
    assert set(override) == set(_compose()["services"])
    assert all(s == {"pull_policy": "never"} for s in override.values())


def test_scripts_share_the_image_list():
    for path in ("Makefile", "scripts/ops/release.sh", "scripts/offline/build-bundle.sh",
                 "scripts/offline/preflight.sh"):
        text = (REPO / path).read_text(encoding="utf-8")
        assert "scripts/offline/images.sh" in text, path
        assert "postgres:16-alpine" not in text, f"{path} hard-codes an image; use scripts/offline/images.sh"


@needs_bash
@pytest.mark.parametrize("script", sorted((REPO / "scripts/offline").glob("*.sh")), ids=lambda p: p.name)
def test_shell_syntax(script):
    subprocess.run([BASH, "-n", str(script)], check=True)


# --------------------------------------------------------------------------- installer
STUB_DOCKER = """#!/usr/bin/env bash
# Records calls; behaves like a healthy Docker with every image present.
echo "$*" >> "$STUB_LOG"
case "$1 $2" in
  "info --format") echo "$STUB_ROOT" ;;
  "load "*) cat > /dev/null; echo "Loaded image" ;;
esac
exit 0
"""
FILES = [".env.example", "VERSION", "docker-compose.yml", "docker-compose.offline.yml",
         "infrastructure/offline/images.txt", "scripts/offline/images.sh", "scripts/offline/preflight.sh"]


def _bundle(tmp: Path, version: str) -> Path:
    b = tmp / f"bundle-{version}"
    b.mkdir()
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for rel in FILES:
            data = (REPO / rel).read_bytes().replace(b"\r\n", b"\n")
            if rel == "VERSION":
                data = f"{version}\n".encode()
            info = tarfile.TarInfo(f"codepilot-enterprise-{version}/{rel}")
            info.size, info.mode = len(data), 0o755 if rel.endswith(".sh") else 0o644
            tar.addfile(info, io.BytesIO(data))
    (b / "source.tar.gz").write_bytes(buf.getvalue())
    (b / "images.tar.gz").write_bytes(gzip.compress(b"layers"))
    (b / "images.txt").write_bytes(("\n".join(_image_list(version=version)) + "\n").encode())
    (b / "VERSION").write_bytes(f"{version}\n".encode())
    (b / "install.sh").write_bytes((REPO / "scripts/offline/install.sh").read_bytes().replace(b"\r\n", b"\n"))
    sums = "".join(f"{hashlib.sha256((b / n).read_bytes()).hexdigest()}  {n}\n"
                   for n in ("images.tar.gz", "source.tar.gz", "install.sh", "images.txt", "VERSION"))
    (b / "SHA256SUMS").write_bytes(sums.encode())
    return b


def _run(bundle: Path, tmp: Path, *args: str) -> subprocess.CompletedProcess:
    stub = tmp / "bin"
    stub.mkdir(exist_ok=True)
    (stub / "docker").write_text(STUB_DOCKER, newline="\n")
    (stub / "docker").chmod(0o755)
    env = {**os.environ, "PATH": f"{stub}{os.pathsep}{os.environ['PATH']}", "STUB_LOG": str(tmp / "docker.log"),
           "STUB_ROOT": str(tmp)}
    env.pop("SUDO_USER", None)
    # relative paths: portable between Linux and Git Bash on Windows
    return subprocess.run([BASH, f"{bundle.name}/install.sh", "--dir", "opt", "--execution-dir", "exec", *args],
                          cwd=tmp, capture_output=True, text=True, env=env)


def _env(tmp: Path) -> dict[str, str]:
    lines = (tmp / "opt" / ".env").read_text().splitlines()
    return dict(line.split("=", 1) for line in lines if "=" in line and not line.startswith("#"))


@needs_bash
def test_first_install_then_upgrade_keeps_secrets(tmp_path):
    first = _run(_bundle(tmp_path, "1.0.0"), tmp_path)
    assert first.returncode == 0, first.stdout + first.stderr
    env = _env(tmp_path)
    secrets = [env[k] for k in ("ENCRYPTION_KEY", "SESSION_SECRET", "POSTGRES_PASSWORD", "GRAFANA_ADMIN_PASSWORD")]
    assert all(re.fullmatch(r"[A-Za-z0-9_-]{43}", s) for s in secrets) and len(set(secrets)) == 4
    assert env["CODEPILOT_VERSION"] == "1.0.0"
    assert env["COMPOSE_FILE"] == "docker-compose.yml:docker-compose.offline.yml"
    assert env["EXECUTION_DATA_HOST_DIR"] == "exec" and (tmp_path / "exec").is_dir()
    assert (tmp_path / "opt" / "docker-compose.offline.yml").is_file()
    log = (tmp_path / "docker.log").read_text()
    assert "load" in log and "pull" not in log  # never contacts a registry
    assert "Edit" in first.stdout and "APP_URL" in first.stdout

    second = _run(_bundle(tmp_path, "1.1.0"), tmp_path)
    assert second.returncode == 0, second.stdout + second.stderr
    env2 = _env(tmp_path)
    assert env2["CODEPILOT_VERSION"] == "1.1.0" and env2["ENCRYPTION_KEY"] == env["ENCRYPTION_KEY"]
    assert "Upgrading" in second.stdout and "make backup" in second.stdout


@needs_bash
def test_corrupted_bundle_is_refused(tmp_path):
    bundle = _bundle(tmp_path, "1.0.0")
    (bundle / "images.tar.gz").write_bytes(b"tampered")
    result = _run(bundle, tmp_path)
    assert result.returncode != 0 and "checksum mismatch" in result.stderr
    assert not (tmp_path / "opt").exists()


@needs_bash
def test_preflight_reports_what_to_fix(tmp_path):
    assert _run(_bundle(tmp_path, "1.0.0"), tmp_path).returncode == 0
    stub = tmp_path / "bin"
    env = {**os.environ, "PATH": f"{stub}{os.pathsep}{os.environ['PATH']}", "STUB_LOG": str(tmp_path / "d.log"),
           "STUB_ROOT": str(tmp_path)}
    run = subprocess.run([BASH, "scripts/offline/preflight.sh"], cwd=tmp_path / "opt", capture_output=True,
                         text=True, env=env)
    assert run.returncode == 1
    assert "FAIL  APP_URL is not set" in run.stdout and "ok    ENCRYPTION_KEY is set" in run.stdout
    assert "WARN  ADMIN_PASSWORD is empty" in run.stdout
