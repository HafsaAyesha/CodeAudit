"""Password hashing and opaque token helpers (SEC-2, SEC-3).

Passwords are stored only as Argon2 hashes. Session ids and reset tokens are random 256-bit
values; only their SHA-256 hashes are stored, so a database leak does not expose live tokens.
"""

import hashlib
import secrets

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

_hasher = PasswordHasher()


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    try:
        return _hasher.verify(password_hash, password)
    except (VerificationError, InvalidHashError):
        return False


def needs_rehash(password_hash: str) -> bool:
    return _hasher.check_needs_rehash(password_hash)


# A real hash to verify against when the email is unknown, so response time does not reveal
# whether an account exists (FR2.3).
DUMMY_PASSWORD_HASH = _hasher.hash("codeaudit-dummy-password")


def new_token() -> str:
    """A URL-safe random token carrying 256 bits of entropy."""
    return secrets.token_urlsafe(32)


def new_code(digits: int = 6) -> str:
    """A random numeric code, such as the 6-digit email verification code."""
    return f"{secrets.randbelow(10**digits):0{digits}d}"


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()
