"""Data access for LLM provider keys (SDS 3.5.7): at most one per user and provider."""

from sqlalchemy import select

from app.business.entities import ProviderKey
from app.persistence.database import models as M
from app.persistence.database.unit_of_work import UnitOfWork, orm
from app.persistence.mappings import maybe, to_entity
from app.persistence.repositories import base


def for_user(uow: UnitOfWork, user_id: int) -> dict[str, ProviderKey]:
    rows = orm(uow).scalars(select(M.ProviderKey).where(M.ProviderKey.user_id == user_id)).all()
    return {k.provider: to_entity(k) for k in rows}


def get(uow: UnitOfWork, key_id: int) -> ProviderKey | None:
    return base.get(uow, ProviderKey, key_id)


def add(uow: UnitOfWork, key: ProviderKey) -> ProviderKey:
    return base.add(uow, key)


def save(uow: UnitOfWork, key: ProviderKey) -> ProviderKey:
    return base.save(uow, key)


def delete(uow: UnitOfWork, key: ProviderKey) -> None:
    base.delete(uow, key)


def clear_default(uow: UnitOfWork, user_id: int) -> None:
    """Unset every default of the user first, so the one-default index never sees two."""
    for row in orm(uow).scalars(select(M.ProviderKey).where(M.ProviderKey.user_id == user_id)):
        row.is_default = False
    orm(uow).flush()


def verified(uow: UnitOfWork, user_id: int, provider: str) -> ProviderKey | None:
    return maybe(
        orm(uow).scalar(
            select(M.ProviderKey).where(
                M.ProviderKey.user_id == user_id,
                M.ProviderKey.provider == provider,
                M.ProviderKey.status == "VERIFIED",
            )
        )
    )


def default_provider(uow: UnitOfWork, user_id: int) -> str | None:
    return orm(uow).scalar(
        select(M.ProviderKey.provider).where(
            M.ProviderKey.user_id == user_id,
            M.ProviderKey.is_default.is_(True),
            M.ProviderKey.status == "VERIFIED",
        )
    )
