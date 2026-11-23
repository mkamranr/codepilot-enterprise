"""Workspace path confinement, safe archive extraction, redaction and secret encryption."""

import io
import tarfile

import pytest

from app.core.encryption import SecretCipher, mask_secret
from app.core.exceptions import ValidationError
from app.core.redaction import redact_text, redact_value
from app.modules.repository_intelligence.context_builder import build_context, snapshot
from app.modules.repository_intelligence.workspace import Workspace
from tests.conftest import repo_archive


def _tar(entries: list[tuple[str, bytes | None, str]]) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for name, data, kind in entries:
            info = tarfile.TarInfo(name)
            if kind == "symlink":
                info.type, info.linkname = tarfile.SYMTYPE, "/etc/passwd"
                tar.addfile(info)
            else:
                info.size = len(data or b"")
                tar.addfile(info, io.BytesIO(data or b""))
    return buf.getvalue()


@pytest.fixture
def ws() -> Workspace:
    w = Workspace("unit-ws")
    w.extract_archive(repo_archive())
    return w


def test_extraction_strips_top_folder_and_skips_dangerous_entries():
    w = Workspace("unit-evil")
    count = w.extract_archive(_tar([
        ("repo-sha/ok.py", b"x = 1\n", "file"),
        ("repo-sha/../../escape.txt", b"no", "file"),
        ("repo-sha/.git/config", b"[core]", "file"),
        ("repo-sha/link", None, "symlink"),
    ]))
    assert count == 1 and (w.work / "ok.py").is_file()
    assert not (w.root.parent / "escape.txt").exists() and not (w.work / "link").exists()
    assert not (w.work / ".git").exists()


@pytest.mark.parametrize("path", ["../outside.txt", "/etc/passwd", "a/../../b", "C:/x", "a\\b", ".git/config",
                                  ".env", "./.env", "config/.env.production", "certs/server.pem", "id_rsa"])
def test_path_guards(ws, path):
    with pytest.raises(ValidationError):
        ws.write(path, "x")


def test_read_write_and_diff(ws):
    assert "apply_discount" in ws.read("billing/discounts.py")
    ws.write("./billing/new_module.py", "VALUE = 1\n")
    ws.write("billing/discounts.py", ws.read("billing/discounts.py").replace("percent / 100", "min(percent, 100) / 100"))
    changes = {c.path: c for c in ws.changes()}
    assert changes["billing/new_module.py"].change_type == "added"
    assert changes["billing/discounts.py"].change_type == "modified" and changes["billing/discounts.py"].additions == 1
    ws.mark_committed()
    assert ws.changes(baseline="committed") == []
    ws.delete("billing/new_module.py")
    assert [c.change_type for c in ws.changes(baseline="committed")] == ["deleted"]


def test_scanner_excludes_secrets_and_dependencies(ws):
    snap = snapshot(ws)
    paths = {f.path for f in snap.files}
    assert "billing/discounts.py" in paths
    assert ".env" not in paths and not any(p.startswith("node_modules/") for p in paths)
    ctx = build_context(ws, query_texts=["discount percent negative total"], token_budget=4000, snap=snap)
    assert ctx and ctx[0].path in ("billing/discounts.py", "tests/test_discounts.py")
    assert all("SECRET" not in f.content for f in ctx)


def test_redaction():
    text = ("token glpat-abcdefghijklmnopqrstu and Bearer eyJhbGciOiJIUzI1NiJ9.abc.def "
            "https://oauth2:supersecret@gitlab.local/x.git password=hunter2 sk-abcdefghijklmnopqrstuvwx AKIAABCDEFGHIJKLMNOP")
    out = redact_text(text)
    for secret in ("glpat-abcdefghijklmnopqrstu", "eyJhbGciOiJIUzI1NiJ9", "supersecret", "hunter2",
                   "sk-abcdefghijklmnopqrstuvwx", "AKIAABCDEFGHIJKLMNOP"):
        assert secret not in out, secret
    assert redact_text("custom-value-123", extra_secrets=["custom-value-123"]) != "custom-value-123"
    nested = redact_value({"access_token": "abc", "inner": [{"client_secret": "x", "ok": "fine"}]})
    assert nested["access_token"] != "abc" and nested["inner"][0]["client_secret"] != "x"
    assert nested["inner"][0]["ok"] == "fine"


def test_encryption_roundtrip_and_rotation():
    old = SecretCipher("old-key-material-0123456789abcdef")
    token = old.encrypt("gitlab-refresh-token")
    assert token.startswith("v1:") and "gitlab-refresh-token" not in token
    rotated = SecretCipher("new-key-material-0123456789abcdef", previous=["old-key-material-0123456789abcdef"])
    assert rotated.decrypt(token) == "gitlab-refresh-token" and rotated.needs_rotation(token)
    assert not rotated.needs_rotation(rotated.encrypt("x"))
    with pytest.raises(Exception):
        SecretCipher("another-key-material-0123456789ab").decrypt(token)
    tampered = token[:-4] + ("AAAA" if not token.endswith("AAAA") else "BBBB")
    with pytest.raises(Exception):
        old.decrypt(tampered)
    assert "refresh" not in (mask_secret("gitlab-refresh-token") or "")


def test_production_settings_refuse_weak_secrets():
    import pytest
    from pydantic import ValidationError

    from app.config import Settings

    with pytest.raises(ValidationError, match="SESSION_SECRET"):
        Settings(_env_file=None, app_env="production", session_secret="short", encryption_key="k" * 32,
                 cookie_secure=True)
    with pytest.raises(ValidationError, match="COOKIE_SECURE"):
        Settings(_env_file=None, app_env="production", session_secret="s" * 40, encryption_key="k" * 32)
    ok = Settings(_env_file=None, app_env="production", session_secret="s" * 40, encryption_key="k" * 32,
                  cookie_secure=True)
    assert ok.is_production
