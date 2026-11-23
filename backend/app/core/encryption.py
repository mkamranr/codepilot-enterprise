"""Encryption of secrets at rest (AES-256-GCM, versioned with key ids for rotation).

Ciphertext format: ``v1:<key_id>:<base64url(nonce || ciphertext)>``
"""

import base64
import hashlib
import os
from functools import lru_cache

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.hashes import SHA256
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from app.config import get_settings
from app.core.exceptions import ConfigurationError

_PREFIX = "v1"


def _derive_key(material: str) -> bytes:
    raw: bytes
    try:
        decoded = base64.urlsafe_b64decode(material + "=" * (-len(material) % 4))
        raw = decoded if len(decoded) == 32 else material.encode()
    except Exception:
        raw = material.encode()
    if len(raw) == 32:
        return raw
    return HKDF(algorithm=SHA256(), length=32, salt=b"codepilot-enterprise", info=b"secret-encryption").derive(raw)


def _key_id(key: bytes) -> str:
    return hashlib.sha256(key).hexdigest()[:8]


class SecretCipher:
    def __init__(self, primary: str, previous: list[str] | None = None) -> None:
        if not primary:
            raise ConfigurationError("ENCRYPTION_KEY is not configured.")
        self._primary = _derive_key(primary)
        self._keys = {_key_id(self._primary): self._primary}
        for p in previous or []:
            if p:
                k = _derive_key(p)
                self._keys[_key_id(k)] = k

    @property
    def primary_key_id(self) -> str:
        return _key_id(self._primary)

    def encrypt(self, plaintext: str | None) -> str | None:
        if plaintext is None or plaintext == "":
            return None
        nonce = os.urandom(12)
        ct = AESGCM(self._primary).encrypt(nonce, plaintext.encode(), None)
        return f"{_PREFIX}:{self.primary_key_id}:{base64.urlsafe_b64encode(nonce + ct).decode()}"

    def decrypt(self, token: str | None) -> str | None:
        if not token:
            return None
        try:
            prefix, kid, payload = token.split(":", 2)
        except ValueError as exc:
            raise ConfigurationError("Malformed encrypted value.") from exc
        if prefix != _PREFIX or kid not in self._keys:
            raise ConfigurationError("Encrypted value uses an unknown key; check ENCRYPTION_KEY rotation settings.")
        blob = base64.urlsafe_b64decode(payload)
        return AESGCM(self._keys[kid]).decrypt(blob[:12], blob[12:], None).decode()

    def needs_rotation(self, token: str | None) -> bool:
        return bool(token) and token.split(":", 2)[1] != self.primary_key_id


@lru_cache
def get_cipher() -> SecretCipher:
    s = get_settings()
    return SecretCipher(s.encryption_key, [k.strip() for k in s.encryption_keys_previous.split(",")])


def mask_secret(value: str | None) -> str | None:
    if not value:
        return None
    return "********" + (value[-4:] if len(value) > 12 else "")
