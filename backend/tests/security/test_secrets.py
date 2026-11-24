"""Secret scanning (precision and recall), the commit-time gate, and encryption key rotation."""

import pytest
from sqlalchemy import select

from app.core.encryption import SecretCipher
from app.core.secret_scanner import scan_added_lines, scan_text
from app.database.models import GitLabInstance

FLAGGED = {
    'TOKEN = "glpat-' + "x1Y2z3" * 4 + '"': "gitlab_token",
    'gh = "ghp_' + "A1b2" * 9 + '"': "github_token",
    "aws_key = 'AKIAIOSFODNN7EXAMPLE'": "aws_access_key",
    'k = "AIza' + "Sy0123456789abcdefghijklmnopqrstuvw" + '"': "google_api_key",
    'slack = "xoxb-123456789012-abcdefghij"': "slack_token",
    'stripe = "sk_live_' + "4eC39HqLyjWDarjtT1zdp7dc" + '"': "stripe_key",
    "-----BEGIN OPENSSH PRIVATE KEY-----": "private_key",
    'DATABASE_URL = "postgres://app:Pr0d-Passw0rd!@db.internal/app"': "url_credentials",
    'db_password = "Xk9#mP2$vL8qR4tw"': "hardcoded_credential",
    '"client_secret": "a8F3k2LmQ9zX7vB1nR5t"': "hardcoded_credential",
    "auth = 'eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.dozjgNryP4J3jVmNHl0w5N_XgL0n3I9PlFUP0THsR8U'": "jwt",
}

CLEAN = [
    "password = form.password",
    'api_key = os.environ["API_KEY"]',
    'token = settings.get("token")',
    'password: "changeme"',
    'secret = "${APP_SECRET}"',
    'API_KEY = "your-api-key-here"',
    'DATABASE_URL = "postgresql://codepilot:codepilot@localhost/codepilot"',
    'REDIS_URL = "redis://:${REDIS_PASSWORD}@redis:6379"',
    'password_hint = "Use at least twelve characters"',
    "def check_token(token: str) -> bool:",
    'label = "Password"',
]


@pytest.mark.parametrize("line,kind", FLAGGED.items())
def test_scanner_finds_secrets(line, kind):
    found = scan_text(line)
    assert [f.kind for f in found] == [kind]
    assert found[0].line == 1
    # previews never contain the full secret
    assert line.split("=", 1)[-1].strip().strip("'\"")[6:] not in found[0].preview or kind == "private_key"


@pytest.mark.parametrize("line", CLEAN)
def test_scanner_ignores_ordinary_code(line):
    assert scan_text(line) == []


def test_only_added_diff_lines_are_scanned():
    diff = ("--- a/app.py\n+++ b/app.py\n@@ -1,2 +1,2 @@\n-OLD = 'AKIAIOSFODNN7EXAMPLE'\n"
            " keep = 1\n+NEW = 'AKIAIOSFODNN7EXAMPLF'\n")
    found = scan_added_lines(diff)
    assert len(found) == 1 and found[0].kind == "aws_access_key"
    assert scan_added_lines("-removed = 'AKIAIOSFODNN7EXAMPLE'\n") == []


async def test_rotation_reencrypts_every_secret(session_factory, gitlab_instance, monkeypatch):
    from app.core import encryption
    from app.modules.security.key_rotation import rotate_secrets, stale_secret_count

    old = encryption.get_cipher()
    async with session_factory() as db:
        assert await stale_secret_count(db) == 0
    new = SecretCipher("a-brand-new-primary-key-0123456789", ["test-encryption-key-material-0123456789"])
    monkeypatch.setattr(encryption, "get_cipher", lambda: new)
    import app.modules.security.key_rotation as kr

    monkeypatch.setattr(kr, "get_cipher", lambda: new)
    async with session_factory() as db:
        assert await stale_secret_count(db) == 1  # the GitLab client secret
        report = await rotate_secrets(db)
        await db.commit()
    assert report == {"gitlab_instances.encrypted_client_secret": 1}
    async with session_factory() as db:
        inst = (await db.execute(select(GitLabInstance))).scalar_one()
        assert inst.encrypted_client_secret.startswith(f"v1:{new.primary_key_id}:")
        assert new.decrypt(inst.encrypted_client_secret) == "s3cret"
        assert await stale_secret_count(db) == 0
        assert await rotate_secrets(db) == {}  # idempotent
    with pytest.raises(Exception):
        old.decrypt(inst.encrypted_client_secret)  # old key alone can no longer read it
