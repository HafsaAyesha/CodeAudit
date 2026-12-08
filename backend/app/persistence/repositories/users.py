"""Data access for accounts: users, sessions and password-reset tokens (SDS 3.5.1 to 3.5.3)."""

from datetime import datetime

from sqlalchemy import select, text, update
from sqlalchemy.orm import Session

from app.persistence.database.models import PasswordResetToken, User, UserSession


def get(db: Session, user_id: int) -> User | None:
    return db.get(User, user_id)


def by_email(db: Session, email: str, for_update: bool = False) -> User | None:
    stmt = select(User).where(User.email == email)
    if for_update:
        stmt = stmt.with_for_update()
    return db.scalar(stmt)


def email_taken(db: Session, email: str, except_user_id: int | None = None) -> bool:
    stmt = select(User.id).where(User.email == email)
    if except_user_id is not None:
        stmt = stmt.where(User.id != except_user_id)
    return db.scalar(stmt) is not None


def add(db: Session, user: User) -> User:
    db.add(user)
    return user


def delete(db: Session, user: User) -> None:
    """Rows the user owns go with it through ON DELETE CASCADE (rule R7)."""
    db.delete(user)


def add_session(db: Session, session: UserSession) -> UserSession:
    db.add(session)
    return session


def session_by_token_hash(db: Session, token_hash: str) -> UserSession | None:
    return db.scalar(select(UserSession).where(UserSession.token_hash == token_hash))


def end_open_sessions(
    db: Session, user_id: int, ended_at: datetime, except_session_id: int | None = None
) -> None:
    stmt = (
        update(UserSession)
        .where(UserSession.user_id == user_id, UserSession.ended_at.is_(None))
        .values(ended_at=ended_at)
    )
    if except_session_id is not None:
        stmt = stmt.where(UserSession.id != except_session_id)
    db.execute(stmt)


def cancel_open_reset_tokens(db: Session, user_id: int) -> None:
    db.execute(
        update(PasswordResetToken)
        .where(
            PasswordResetToken.user_id == user_id,
            PasswordResetToken.used_at.is_(None),
            PasswordResetToken.cancelled.is_(False),
        )
        .values(cancelled=True)
    )


def add_reset_token(db: Session, token: PasswordResetToken) -> PasswordResetToken:
    db.add(token)
    return token


def reset_token_by_hash(db: Session, token_hash: str) -> PasswordResetToken | None:
    """Locked, so two submissions of one link can't both succeed."""
    return db.scalar(
        select(PasswordResetToken)
        .where(PasswordResetToken.token_hash == token_hash)
        .with_for_update()
    )


# Advisory-lock namespace for work that must not overlap with deleting the account. A Pull
# Request is created inside one API request, so it has no stored status to check; it holds
# this lock (keyed by user id) for its transaction instead.
ACCOUNT_WORK_LOCK = 0x0CA1


def hold_account_work_lock(db: Session, user_id: int) -> None:
    """Held until the current transaction ends."""
    db.execute(
        text("SELECT pg_advisory_xact_lock(:ns, :uid)"),
        {"ns": ACCOUNT_WORK_LOCK, "uid": user_id},
    )


def try_account_work_lock(db: Session, user_id: int) -> bool:
    """Take the lock if it is free (held to the end of this transaction); False if taken."""
    return bool(
        db.scalar(
            text("SELECT pg_try_advisory_xact_lock(:ns, :uid)"),
            {"ns": ACCOUNT_WORK_LOCK, "uid": user_id},
        )
    )


def lock(db: Session, user_id: int) -> None:
    """Lock the user's row to the end of the transaction, to serialise per-user changes."""
    db.execute(select(User.id).where(User.id == user_id).with_for_update())
