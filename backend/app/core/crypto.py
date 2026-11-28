"""Encryption of provider API keys at rest (SEC-3).

Keys are encrypted with Fernet using FERNET_KEY from the server environment, never stored in
the database. Outside production a fixed development key is used when none is configured, so
local setups work without extra steps; production refuses to start encrypting without one.
"""

import base64
import hashlib
from functools import lru_cache

from cryptography.fernet import Fernet, InvalidToken

from app.core.config import get_settings

_DEV_SEED = b"codeaudit-development-only-fernet-key"


class KeyDecryptionError(Exception):
    """The stored key cannot be decrypted (the server's FERNET_KEY changed)."""


@lru_cache
def _fernet() -> Fernet:
    settings = get_settings()
    if settings.fernet_key:
        return Fernet(settings.fernet_key.encode())
    if settings.is_production:
        raise RuntimeError("FERNET_KEY must be set in production.")
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(_DEV_SEED).digest()))


def encrypt(secret: str) -> bytes:
    return _fernet().encrypt(secret.encode())


def decrypt(token: bytes) -> str:
    try:
        return _fernet().decrypt(token).decode()
    except InvalidToken as exc:
        raise KeyDecryptionError("Stored key cannot be decrypted.") from exc
