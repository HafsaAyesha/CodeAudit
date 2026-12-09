"""Request dependency for the authenticated user."""

from dataclasses import dataclass

from fastapi import Depends, Request

from app.business.entities import User, UserSession
from app.business.services.authentication import sessions
from app.business.transactions import UnitOfWork
from app.core.config import get_settings
from app.presentation.dependencies.database import get_uow


@dataclass
class AuthContext:
    user: User
    session: UserSession


def get_auth(request: Request, uow: UnitOfWork = Depends(get_uow)) -> AuthContext:
    """Require a valid, unexpired session (FR2.4). Every protected route depends on this."""
    user, session = sessions.authenticate(
        uow, request.cookies.get(get_settings().session_cookie_name)
    )
    return AuthContext(user=user, session=session)


def current_user(auth: AuthContext = Depends(get_auth)) -> User:
    return auth.user
