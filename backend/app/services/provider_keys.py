"""Provider API keys (FR3.22 to FR3.26, FR18.8, FR18.9).

A key is saved only after a test request succeeds. It is stored Fernet-encrypted and never
returned to the browser; only its last four characters are shown. This module is the only place
that encrypts or decrypts keys: fix generation (Module 4) gets a key through `api_key_for`.
"""

import re
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import crypto
from app.core.errors import ApiError
from app.llm import all_providers, get_provider
from app.llm.base import (
    AUTH_ERROR,
    MODEL_UNAVAILABLE,
    QUOTA_EXCEEDED,
    RATE_LIMITED,
    TIMEOUT,
    ProviderError,
)
from app.models import ProviderKey, User
from app.models.ai import PROVIDERS

NOTICE = (
    "When you request a fix, the finding's evidence and the code around it are sent to the "
    "provider you choose, under that provider's terms. Usage is billed to your own provider "
    "account. Keys are stored encrypted and never shown again in full."
)
INVALID_REASON = "Replace this key to use it again."
# Provider keys are printable ASCII without spaces; anything else can't go in an HTTP header.
KEY_RE = re.compile(r"^[\x21-\x7e]{8,500}$")


def _verify_failed(label: str, exc: ProviderError) -> ApiError:
    """E3.29 / E3.30: a safe message per failure kind. The provider's own text is never shown,
    so nothing it echoes back (such as part of the key) reaches the browser."""
    if exc.kind == AUTH_ERROR:
        message = "The provider rejected this key."
        return ApiError(422, "key_rejected", message, fields={"api_key": message})
    if exc.kind == QUOTA_EXCEEDED:
        message = f"This key works, but its {label} quota or credit is used up."
        return ApiError(422, "quota_exceeded", message, fields={"api_key": message})
    if exc.kind == MODEL_UNAVAILABLE:
        message = f"This key can't use the model CodeAudit uses for {label}."
        return ApiError(422, "model_unavailable", message, fields={"api_key": message})
    # Temporary: the user can Retry; nothing is saved.
    if exc.kind == RATE_LIMITED:
        return ApiError(503, "rate_limited", f"{label} is limiting requests. Try again shortly.")
    if exc.kind == TIMEOUT:
        return ApiError(504, "provider_timeout", f"{label} did not respond in time. Try again.")
    return ApiError(
        502, "provider_unreachable", f"Couldn't reach {label} to check the key. Try again."
    )


def _lock_user(db: Session, user: User) -> None:
    """Serialise key changes per user, so two saves can't both insert a row or a default."""
    db.execute(select(User.id).where(User.id == user.id).with_for_update())


def _check_provider(provider: str) -> str:
    provider = provider.upper()
    if provider not in PROVIDERS:
        raise ApiError(404, "not_found", "Unknown provider.")
    return provider


def keys_of(db: Session, user: User) -> dict[str, ProviderKey]:
    rows = db.scalars(select(ProviderKey).where(ProviderKey.user_id == user.id)).all()
    return {k.provider: k for k in rows}


def overview(db: Session, user: User) -> dict:
    keys = keys_of(db, user)
    out = []
    default = None
    for p in all_providers():
        key = keys.get(p.name)
        if key and key.is_default:
            default = p.name
        out.append(
            {
                "provider": p.name,
                "label": p.label,
                "model": p.model,
                "status": key.status if key else "NOT_CONFIGURED",
                "key_last_four": key.key_last_four if key else None,
                "is_default": bool(key and key.is_default),
                "verified_at": key.verified_at if key else None,
                "status_reason": key.status_reason if key else None,
            }
        )
    return {"providers": out, "default_provider": default, "notice": NOTICE}


def save_key(db: Session, user: User, provider: str, api_key: str) -> None:
    provider = _check_provider(provider)
    api_key = api_key.strip()
    if not KEY_RE.match(api_key):
        raise ApiError(
            422,
            "validation_error",
            "Enter a valid API key.",
            fields={"api_key": "Enter a valid API key."},
        )
    impl = get_provider(provider)
    try:
        impl.verify_key(api_key)
    except ProviderError as exc:
        raise _verify_failed(impl.label, exc) from None
    _lock_user(db, user)
    keys = keys_of(db, user)
    key = keys.get(provider)
    if key is None:
        key = ProviderKey(user_id=user.id, provider=provider)
        db.add(key)
    key.encrypted_key = crypto.encrypt(api_key)
    key.key_last_four = api_key[-4:]
    key.status = "VERIFIED"
    key.status_reason = None
    key.verified_at = datetime.now(UTC)
    if not any(k.is_default and k.status == "VERIFIED" for k in keys.values()):
        for k in keys.values():
            k.is_default = False
        db.flush()
        key.is_default = True
    db.commit()


def _promote_another(db: Session, user: User, exclude: str) -> None:
    for k in keys_of(db, user).values():
        k.is_default = False
    db.flush()
    for name in (p.name for p in all_providers()):
        k = keys_of(db, user).get(name)
        if k and name != exclude and k.status == "VERIFIED":
            k.is_default = True
            return


def remove_key(db: Session, user: User, provider: str) -> None:
    provider = _check_provider(provider)
    _lock_user(db, user)
    key = keys_of(db, user).get(provider)
    if key is None:
        raise ApiError(404, "not_found", "No key is saved for this provider.")
    was_default = key.is_default
    db.delete(key)
    db.flush()
    if was_default:
        _promote_another(db, user, provider)
    db.commit()


def set_default(db: Session, user: User, provider: str) -> None:
    provider = _check_provider(provider)
    _lock_user(db, user)
    keys = keys_of(db, user)
    key = keys.get(provider)
    if key is None or key.status != "VERIFIED":
        raise ApiError(
            422, "validation_error", "Only a provider with a verified key can be the default."
        )
    for k in keys.values():
        k.is_default = False
    db.flush()
    key.is_default = True
    db.commit()


def mark_invalid(db: Session, key: ProviderKey, reason: str = INVALID_REASON) -> None:
    """FR18.9 / E3.33. A rejected default stops being the default."""
    key.status = "INVALID"
    key.status_reason = reason
    if key.is_default:
        user = db.get(User, key.user_id)
        assert user is not None
        _promote_another(db, user, key.provider)


def api_key_for(db: Session, key: ProviderKey) -> str | None:
    """The plaintext key for a provider request, for fix generation only. A key that can no
    longer be decrypted (the server's FERNET_KEY changed) is marked Invalid; returns None."""
    try:
        return crypto.decrypt(key.encrypted_key)
    except crypto.KeyDecryptionError:
        mark_invalid(db, key)
        return None


def usable_key(db: Session, user_id: int, provider: str) -> ProviderKey | None:
    return db.scalar(
        select(ProviderKey).where(
            ProviderKey.user_id == user_id,
            ProviderKey.provider == provider,
            ProviderKey.status == "VERIFIED",
        )
    )


def default_provider(db: Session, user_id: int) -> str | None:
    return db.scalar(
        select(ProviderKey.provider).where(
            ProviderKey.user_id == user_id,
            ProviderKey.is_default.is_(True),
            ProviderKey.status == "VERIFIED",
        )
    )
