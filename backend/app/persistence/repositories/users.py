"""Data access for accounts: users, sessions and password-reset tokens (SDS 3.5.1 to 3.5.3)."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import select, text, update

from app.business.entities import PasswordResetToken, User, UserSession
from app.persistence.database import models as M
from app.persistence.database.unit_of_work import UnitOfWork, orm
from app.persistence.mappings import maybe
from app.persistence.repositories import base


def get(uow: UnitOfWork, user_id: int) -> User | None:
    return base.get(uow, User, user_id)


def by_email(uow: UnitOfWork, email: str, for_update: bool = False) -> User | None:
    stmt = select(M.User).where(M.User.email == email)
    if for_update:
        stmt = stmt.with_for_update()
    return maybe(orm(uow).scalar(stmt))


def email_taken(uow: UnitOfWork, email: str, except_user_id: int | None = None) -> bool:
    stmt = select(M.User.id).where(M.User.email == email)
    if except_user_id is not None:
        stmt = stmt.where(M.User.id != except_user_id)
    return orm(uow).scalar(stmt) is not None


def add(uow: UnitOfWork, user: User) -> User:
    return base.add(uow, user)


def save(uow: UnitOfWork, user: User) -> User:
    return base.save(uow, user)


def delete(uow: UnitOfWork, user: User) -> None:
    """Rows the user owns go with it through ON DELETE CASCADE (rule R7)."""
    base.delete(uow, user)


def add_session(uow: UnitOfWork, session: UserSession) -> UserSession:
    return base.add(uow, session)


def save_session(uow: UnitOfWork, session: UserSession) -> UserSession:
    return base.save(uow, session)


def session_by_token_hash(uow: UnitOfWork, token_hash: str) -> UserSession | None:
    return maybe(
        orm(uow).scalar(select(M.UserSession).where(M.UserSession.token_hash == token_hash))
    )


def end_open_sessions(
    uow: UnitOfWork, user_id: int, ended_at: datetime, except_session_id: UUID | None = None
) -> None:
    stmt = (
        update(M.UserSession)
        .where(M.UserSession.user_id == user_id, M.UserSession.ended_at.is_(None))
        .values(ended_at=ended_at)
    )
    if except_session_id is not None:
        stmt = stmt.where(M.UserSession.id != except_session_id)
    orm(uow).execute(stmt)


def cancel_open_reset_tokens(uow: UnitOfWork, user_id: int) -> None:
    orm(uow).execute(
        update(M.PasswordResetToken)
        .where(
            M.PasswordResetToken.user_id == user_id,
            M.PasswordResetToken.used_at.is_(None),
            M.PasswordResetToken.cancelled.is_(False),
        )
        .values(cancelled=True)
    )


def add_reset_token(uow: UnitOfWork, token: PasswordResetToken) -> PasswordResetToken:
    return base.add(uow, token)


def save_reset_token(uow: UnitOfWork, token: PasswordResetToken) -> PasswordResetToken:
    return base.save(uow, token)


def reset_token_by_hash(uow: UnitOfWork, token_hash: str) -> PasswordResetToken | None:
    """Locked, so two submissions of one link can't both succeed."""
    return maybe(
        orm(uow).scalar(
            select(M.PasswordResetToken)
            .where(M.PasswordResetToken.token_hash == token_hash)
            .with_for_update()
        )
    )


# Advisory-lock namespace for work that must not overlap with deleting the account. A Pull
# Request is created inside one API request, so it has no stored status to check; it holds
# this lock (keyed by user id) for its transaction instead.
ACCOUNT_WORK_LOCK = 0x0CA1


def hold_account_work_lock(uow: UnitOfWork, user_id: int) -> None:
    """Held until the current transaction ends."""
    orm(uow).execute(
        text("SELECT pg_advisory_xact_lock(:ns, :uid)"),
        {"ns": ACCOUNT_WORK_LOCK, "uid": user_id},
    )


def try_account_work_lock(uow: UnitOfWork, user_id: int) -> bool:
    """Take the lock if it is free (held to the end of this transaction); False if taken."""
    return bool(
        orm(uow).scalar(
            text("SELECT pg_try_advisory_xact_lock(:ns, :uid)"),
            {"ns": ACCOUNT_WORK_LOCK, "uid": user_id},
        )
    )


def lock(uow: UnitOfWork, user_id: int) -> None:
    """Lock the user's row to the end of the transaction, to serialise per-user changes."""
    orm(uow).execute(select(M.User.id).where(M.User.id == user_id).with_for_update())
