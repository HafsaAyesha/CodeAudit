"""Server-side session management (FR2.3, SEC-1).

A session id is a random 256-bit token sent only in an HttpOnly cookie; the database stores its
SHA-256 hash. A session expires 60 minutes after its last activity.
"""

from datetime import UTC, datetime, timedelta
from uuid import UUID

from app.business.entities import User, UserSession
from app.business.exceptions import BusinessError, ErrorKind
from app.business.transactions import UnitOfWork
from app.core.config import get_settings
from app.persistence.repositories import users
from app.persistence.security.hashing import hash_token, new_token


def now() -> datetime:
    return datetime.now(UTC)


def create_session(uow: UnitOfWork, user: User) -> str:
    """Start a new session for the user and return the raw token for the cookie."""
    token = new_token()
    ts = now()
    users.add_session(
        uow,
        UserSession(
            user_id=user.id,
            token_hash=hash_token(token),
            last_activity_at=ts,
            expires_at=ts + timedelta(minutes=get_settings().session_idle_minutes),
        ),
    )
    return token


def find_session(uow: UnitOfWork, token: str) -> UserSession | None:
    return users.session_by_token_hash(uow, hash_token(token))


def is_active(session: UserSession) -> bool:
    return session.ended_at is None and session.expires_at > now()


def touch(uow: UnitOfWork, session: UserSession) -> None:
    """Slide the idle-expiry window forward on activity."""
    ts = now()
    session.last_activity_at = ts
    session.expires_at = ts + timedelta(minutes=get_settings().session_idle_minutes)
    users.save_session(uow, session)


def end_session(uow: UnitOfWork, session: UserSession) -> None:
    session.ended_at = now()
    users.save_session(uow, session)


def authenticate(uow: UnitOfWork, token: str | None) -> tuple[User, UserSession]:
    """FR2.4: a valid, unexpired session; slides its expiry and returns its user."""
    if not token:
        raise BusinessError(ErrorKind.UNAUTHENTICATED, "not_authenticated", "Please log in.")
    session = find_session(uow, token)
    if session is None or session.ended_at is not None:
        raise BusinessError(ErrorKind.UNAUTHENTICATED, "not_authenticated", "Please log in.")
    if not is_active(session):
        raise BusinessError(
            ErrorKind.UNAUTHENTICATED, "session_expired", "Your session has expired."
        )
    touch(uow, session)
    user = users.get(uow, session.user_id)
    uow.commit()
    if user is None:
        raise BusinessError(ErrorKind.UNAUTHENTICATED, "not_authenticated", "Please log in.")
    return user, session


def end_all_sessions(uow: UnitOfWork, user_id: int, except_id: UUID | None = None) -> None:
    users.end_open_sessions(uow, user_id, now(), except_session_id=except_id)
