"""Request dependencies: database session and the authenticated user."""

from dataclasses import dataclass

from fastapi import Depends, Request
from sqlalchemy.orm import Session

from app.business.exceptions import BusinessError, ErrorKind
from app.business.services.authentication import sessions
from app.core.config import get_settings
from app.persistence.database.models import User, UserSession
from app.persistence.database.session import get_db


@dataclass
class AuthContext:
    user: User
    session: UserSession


def get_auth(request: Request, db: Session = Depends(get_db)) -> AuthContext:
    """Require a valid, unexpired session (FR2.4). Every protected route depends on this."""
    token = request.cookies.get(get_settings().session_cookie_name)
    if not token:
        raise BusinessError(ErrorKind.UNAUTHENTICATED, "not_authenticated", "Please log in.")
    session = sessions.find_session(db, token)
    if session is None or session.ended_at is not None:
        raise BusinessError(ErrorKind.UNAUTHENTICATED, "not_authenticated", "Please log in.")
    if not sessions.is_active(session):
        raise BusinessError(
            ErrorKind.UNAUTHENTICATED, "session_expired", "Your session has expired."
        )
    sessions.touch(session)
    db.commit()
    return AuthContext(user=session.user, session=session)


def current_user(auth: AuthContext = Depends(get_auth)) -> User:
    return auth.user
