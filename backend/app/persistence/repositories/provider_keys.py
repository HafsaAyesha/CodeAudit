"""Data access for LLM provider keys (SDS 3.5.7): at most one per user and provider."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.persistence.database.models import ProviderKey


def for_user(db: Session, user_id: int) -> dict[str, ProviderKey]:
    rows = db.scalars(select(ProviderKey).where(ProviderKey.user_id == user_id)).all()
    return {k.provider: k for k in rows}


def add(db: Session, key: ProviderKey) -> ProviderKey:
    db.add(key)
    return key


def delete(db: Session, key: ProviderKey) -> None:
    db.delete(key)


def verified(db: Session, user_id: int, provider: str) -> ProviderKey | None:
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
