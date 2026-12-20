"""Provider API keys (FR3.22 to FR3.26, FR18.8, FR18.9).

A key is saved only after a test request succeeds. It is stored Fernet-encrypted and never
returned to the browser; only its last four characters are shown. This module is the only place
that encrypts or decrypts keys: fix generation (Module 4) gets a key through `api_key_for`.
"""

import re
from datetime import UTC, datetime

from app.business.entities import ProviderKey, User
from app.business.enums import PROVIDERS
from app.business.exceptions import BusinessError, ErrorKind
from app.business.transactions import UnitOfWork
from app.persistence.llm import all_providers, get_provider, local
from app.persistence.llm.base import (
    AUTH_ERROR,
    MODEL_UNAVAILABLE,
    QUOTA_EXCEEDED,
    RATE_LIMITED,
    TIMEOUT,
    ProviderError,
)
from app.persistence.repositories import provider_keys as keys_repo
from app.persistence.repositories import users
from app.persistence.security import encryption as crypto

NOTICE = (
    "When you request a fix, the finding's evidence and the code around it are sent to the "
    "provider you choose, under that provider's terms. Usage is billed to your own provider "
    "account. Keys are stored encrypted and never shown again in full."
)
INVALID_REASON = "Replace this key to use it again."
# Provider keys are printable ASCII without spaces; anything else can't go in an HTTP header.
KEY_RE = re.compile(r"^[\x21-\x7e]{8,500}$")


def _verify_failed(label: str, exc: ProviderError) -> BusinessError:
    """E3.29 / E3.30: a safe message per failure kind. The provider's own text is never shown,
    so nothing it echoes back (such as part of the key) reaches the browser."""
    if exc.kind == AUTH_ERROR:
        message = "The provider rejected this key."
        return BusinessError(
            ErrorKind.INVALID, "key_rejected", message, fields={"api_key": message}
        )
    if exc.kind == QUOTA_EXCEEDED:
        message = f"This key works, but its {label} quota or credit is used up."
        return BusinessError(
            ErrorKind.INVALID, "quota_exceeded", message, fields={"api_key": message}
        )
    if exc.kind == MODEL_UNAVAILABLE:
        message = f"This key can't use the model CodeAudit uses for {label}."
        return BusinessError(
            ErrorKind.INVALID, "model_unavailable", message, fields={"api_key": message}
        )
    # Temporary: the user can Retry; nothing is saved.
    if exc.kind == RATE_LIMITED:
        return BusinessError(
            ErrorKind.UNAVAILABLE,
            "rate_limited",
            f"{label} is limiting requests. Try again shortly.",
        )
    if exc.kind == TIMEOUT:
        return BusinessError(
            ErrorKind.UPSTREAM_TIMEOUT,
            "provider_timeout",
            f"{label} did not respond in time. Try again.",
        )
    return BusinessError(
        ErrorKind.UPSTREAM_ERROR,
        "provider_unreachable",
        f"Couldn't reach {label} to check the key. Try again.",
    )


def _lock_user(uow: UnitOfWork, user: User) -> None:
    """Serialise key changes per user, so two saves can't both insert a row or a default."""
    users.lock(uow, user.id)


def _check_provider(provider: str) -> str:
    provider = provider.upper()
    if provider not in PROVIDERS:
        raise BusinessError(ErrorKind.NOT_FOUND, "not_found", "Unknown provider.")
    return provider


LOCAL = "LOCAL"
MODEL_RE = re.compile(r"^[\w.:/@+\-]{1,200}$")


def local_config(key: ProviderKey) -> local.LocalConfig | None:
    """The saved address and model of a Local LLM row, or None if it can't be read."""
    try:
        return local.unpack(crypto.decrypt(key.encrypted_key))
    except (crypto.KeyDecryptionError, ValueError, KeyError):
        return None


def model_for(uow: UnitOfWork, user_id: int, provider: str) -> str:
    """The model a fix request will use: CodeAudit's for hosted providers, the user's own
    for Local LLM."""
    if provider == LOCAL:
        key = keys_repo.verified(uow, user_id, provider)
        config = local_config(key) if key else None
        if config:
            return config.model
    return get_provider(provider).model


def keys_of(uow: UnitOfWork, user: User) -> dict[str, ProviderKey]:
    return keys_repo.for_user(uow, user.id)


def overview(uow: UnitOfWork, user: User) -> dict:
    keys = keys_of(uow, user)
    out = []
    default = None
    for p in all_providers():
        key = keys.get(p.name)
        if key and key.is_default:
            default = p.name
        config = local_config(key) if key and p.name == LOCAL else None
        out.append(
            {
                "provider": p.name,
                "label": p.label,
                "model": config.model if config else p.model,
                "base_url": config.base_url if config else None,
                "user_configured": p.name == LOCAL,
                "status": key.status if key else "NOT_CONFIGURED",
                "key_last_four": key.key_last_four if key else None,
                "is_default": bool(key and key.is_default),
                "verified_at": key.verified_at if key else None,
                "status_reason": key.status_reason if key else None,
            }
        )
    return {"providers": out, "default_provider": default, "notice": NOTICE}


def _invalid(field: str, message: str) -> BusinessError:
    return BusinessError(ErrorKind.INVALID, "validation_error", message, fields={field: message})


def _local_credential(base_url: str | None, model: str | None, api_key: str) -> str:
    """Local LLM: the address and model are required, the key is optional."""
    try:
        url = local.check_address(base_url or "")
    except local.UnsafeAddress as exc:
        raise _invalid("base_url", str(exc)) from None
    model = (model or "").strip()
    if not MODEL_RE.match(model):
        raise _invalid("model", "Enter the model name, for example llama3.1:8b.")
    if api_key and not KEY_RE.match(api_key):
        raise _invalid("api_key", "Enter a valid API key, or leave it empty.")
    return local.pack(local.LocalConfig(url, model, api_key))


def _local_failed(exc: ProviderError) -> BusinessError:
    """Local LLM check failures, shown next to the field they concern."""
    if exc.kind == AUTH_ERROR:
        return _invalid("api_key", "The server rejected this key.")
    if exc.kind == MODEL_UNAVAILABLE:
        return _invalid("model", exc.message)
    if exc.kind == TIMEOUT:
        return _invalid("base_url", "The server did not respond in time.")
    return _invalid("base_url", exc.message or "Couldn't reach that address.")


def save_key(
    uow: UnitOfWork,
    user: User,
    provider: str,
    api_key: str,
    base_url: str | None = None,
    model: str | None = None,
) -> None:
    provider = _check_provider(provider)
    api_key = api_key.strip()
    impl = get_provider(provider)
    if provider == LOCAL:
        secret = _local_credential(base_url, model, api_key)
        try:
            impl.verify_key(secret)
        except ProviderError as exc:
            raise _local_failed(exc) from None
    else:
        if not KEY_RE.match(api_key):
            raise _invalid("api_key", "Enter a valid API key.")
        secret = api_key
        try:
            impl.verify_key(api_key)
        except ProviderError as exc:
            raise _verify_failed(impl.label, exc) from None
    _lock_user(uow, user)
    keys = keys_of(uow, user)
    key = keys.get(provider)
    is_new = key is None
    if key is None:
        key = ProviderKey(user_id=user.id, provider=provider, is_default=False)
    key.encrypted_key = crypto.encrypt(secret)
    key.key_last_four = api_key[-4:]
    key.status = "VERIFIED"
    key.status_reason = None
    key.verified_at = datetime.now(UTC)
    make_default = not any(k.is_default and k.status == "VERIFIED" for k in keys.values())
    if make_default:
        keys_repo.clear_default(uow, user.id)
    key.is_default = make_default or bool(key.is_default)
    if is_new:
        keys_repo.add(uow, key)
    else:
        keys_repo.save(uow, key)
    uow.commit()


def _promote_another(uow: UnitOfWork, user: User, exclude: str) -> None:
    keys_repo.clear_default(uow, user.id)
    keys = keys_of(uow, user)
    for name in (p.name for p in all_providers()):
        k = keys.get(name)
        if k and name != exclude and k.status == "VERIFIED":
            k.is_default = True
            keys_repo.save(uow, k)
            return


def remove_key(uow: UnitOfWork, user: User, provider: str) -> None:
    provider = _check_provider(provider)
    _lock_user(uow, user)
    key = keys_of(uow, user).get(provider)
    if key is None:
        raise BusinessError(ErrorKind.NOT_FOUND, "not_found", "No key is saved for this provider.")
    was_default = key.is_default
    keys_repo.delete(uow, key)
    if was_default:
        _promote_another(uow, user, provider)
    uow.commit()


def set_default(uow: UnitOfWork, user: User, provider: str) -> None:
    provider = _check_provider(provider)
    _lock_user(uow, user)
    keys = keys_of(uow, user)
    key = keys.get(provider)
    if key is None or key.status != "VERIFIED":
        raise BusinessError(
            ErrorKind.INVALID,
            "validation_error",
            "Only a provider with a verified key can be the default.",
        )
    keys_repo.clear_default(uow, user.id)
    key.is_default = True
    keys_repo.save(uow, key)
    uow.commit()


def mark_invalid(uow: UnitOfWork, key: ProviderKey, reason: str = INVALID_REASON) -> None:
    """FR18.9 / E3.33. A rejected default stops being the default."""
    key.status = "INVALID"
    key.status_reason = reason
    was_default = key.is_default
    keys_repo.save(uow, key)
    if was_default:
        key.is_default = False
        user = users.get(uow, key.user_id)
        assert user is not None
        _promote_another(uow, user, key.provider)


def api_key_for(uow: UnitOfWork, key: ProviderKey) -> str | None:
    """The plaintext key for a provider request, for fix generation only. A key that can no
    longer be decrypted (the server's FERNET_KEY changed) is marked Invalid; returns None."""
    try:
        return crypto.decrypt(key.encrypted_key)
    except crypto.KeyDecryptionError:
        mark_invalid(uow, key)
        return None


def usable_key(uow: UnitOfWork, user_id: int, provider: str) -> ProviderKey | None:
    return keys_repo.verified(uow, user_id, provider)


def default_provider(uow: UnitOfWork, user_id: int) -> str | None:
    return keys_repo.default_provider(uow, user_id)
