"""Server-side session management (FR2.3, SEC-1).

A session id is a random 256-bit token sent only in an HttpOnly cookie; the database stores its
SHA-256 hash. A session expires 60 minutes after its last activity.
"""

from datetime import UTC, datetime, timedelta

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.security import hash_token, new_token
from app.models import User, UserSession


def now() -> datetime:
    return datetime.now(UTC)


def create_session(db: Session, user: User) -> str:
    """Start a new session for the user and return the raw token for the cookie."""
    token = new_token()
    ts = now()
    db.add(
        UserSession(
            user_id=user.id,
            token_hash=hash_token(token),
            last_activity_at=ts,
            expires_at=ts + timedelta(minutes=get_settings().session_idle_minutes),
        )
    )
    return token


def find_session(db: Session, token: str) -> UserSession | None:
    return db.scalar(select(UserSession).where(UserSession.token_hash == hash_token(token)))


def is_active(session: UserSession) -> bool:
    return session.ended_at is None and session.expires_at > now()


def touch(session: UserSession) -> None:
    """Slide the idle-expiry window forward on activity."""
    ts = now()
    session.last_activity_at = ts
    session.expires_at = ts + timedelta(minutes=get_settings().session_idle_minutes)


def end_session(session: UserSession) -> None:
    session.ended_at = now()


def end_all_sessions(db: Session, user_id: int, except_id=None) -> None:
    stmt = (
        update(UserSession)
        .where(UserSession.user_id == user_id, UserSession.ended_at.is_(None))
        .values(ended_at=now())
    )
    if except_id is not None:
        stmt = stmt.where(UserSession.id != except_id)
    db.execute(stmt)
