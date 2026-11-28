"""Provider API keys (FR3.22 to FR3.26, FR18.8, FR18.9).

A key is saved only after a test request succeeds. It is stored Fernet-encrypted and never
returned to the browser; only its last four characters are shown.
"""

from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import crypto
from app.core.errors import ApiError
from app.llm import all_providers, get_provider
from app.llm.base import AUTH_ERROR, ProviderError
from app.models import ProviderKey, User
from app.models.ai import PROVIDERS

NOTICE = (
    "When you request a fix, the finding's evidence and the code around it are sent to the "
    "provider you choose, under that provider's terms. Usage is billed to your own provider "
    "account. Keys are stored encrypted and never shown again in full."
)
INVALID_REASON = "Replace this key to use it again."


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
    if len(api_key) < 8:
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
        if exc.kind == AUTH_ERROR:
            raise ApiError(
                422,
                "key_rejected",
                "The provider rejected this key.",
                fields={"api_key": "The provider rejected this key."},
            ) from exc
        # E3.30: show the error with Retry; nothing is saved.
        raise ApiError(
            502, "provider_unreachable", f"Couldn't verify the key: {exc.message}"
        ) from exc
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
