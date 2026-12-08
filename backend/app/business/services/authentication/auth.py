"""Registration, login and password recovery (FR1, FR2; MK1, MK2.1 to MK2.3).

Business rules only: the routes turn the results into HTTP responses and cookies.
"""

from datetime import timedelta

from app.business.entities import PasswordResetToken, User, UserSession
from app.business.exceptions import BusinessError, DuplicateRecord, ErrorKind
from app.business.services.authentication import sessions
from app.business.transactions import UnitOfWork
from app.core.config import get_settings
from app.persistence.email.smtp import send_email
from app.persistence.repositories import users
from app.persistence.security.hashing import (
    DUMMY_PASSWORD_HASH,
    hash_password,
    hash_token,
    needs_rehash,
    new_token,
    verify_password,
)

INVALID_CREDENTIALS = "Invalid email or password."
EMAIL_TAKEN = "Email already registered. Please log in."
LOCKED = "Too many failed attempts. Try again later or reset your password."
RESET_SENT = (
    "If an account exists for this email, we've sent a reset link. It expires in 30 minutes."
)


def _email_taken() -> BusinessError:
    return BusinessError(
        ErrorKind.CONFLICT, "email_taken", EMAIL_TAKEN, fields={"email": EMAIL_TAKEN}
    )


def register(uow: UnitOfWork, full_name: str, email: str, password: str) -> User:
    """FR1.1 to FR1.5. The account is created without signing in (E1.5)."""
    if users.email_taken(uow, email):
        raise _email_taken()
    try:
        user = users.add(
            uow, User(full_name=full_name, email=email, password_hash=hash_password(password))
        )
        uow.commit()
    except DuplicateRecord as exc:  # concurrent registration with the same email
        raise _email_taken() from exc
    return user


def _locked(user: User) -> BusinessError:
    assert user.locked_until is not None
    return BusinessError(
        ErrorKind.LOCKED, "locked", LOCKED, locked_until=user.locked_until.isoformat()
    )


def login(uow: UnitOfWork, email: str, password: str) -> tuple[User, str]:
    """FR2.3: never reveal whether the email exists; lock for 15 minutes after 5 failures.

    Returns the user and the new session token for the cookie.
    """
    settings = get_settings()
    user = users.by_email(uow, email, for_update=True)
    if user is None:
        verify_password(DUMMY_PASSWORD_HASH, password)  # equalise timing
        raise BusinessError(ErrorKind.UNAUTHENTICATED, "invalid_credentials", INVALID_CREDENTIALS)

    now = sessions.now()
    if user.locked_until and user.locked_until > now:
        raise _locked(user)

    if not verify_password(user.password_hash, password):
        user.failed_login_count += 1
        if user.failed_login_count >= settings.login_max_failures:
            user.locked_until = now + timedelta(minutes=settings.login_lockout_minutes)
            user.failed_login_count = 0
            users.save(uow, user)
            uow.commit()
            raise _locked(user)
        users.save(uow, user)
        uow.commit()
        raise BusinessError(ErrorKind.UNAUTHENTICATED, "invalid_credentials", INVALID_CREDENTIALS)

    user.failed_login_count = 0
    user.locked_until = None
    if needs_rehash(user.password_hash):
        user.password_hash = hash_password(password)
    users.save(uow, user)
    token = sessions.create_session(uow, user)  # a fresh id on every login (rotation)
    uow.commit()
    return user, token


def logout(uow: UnitOfWork, session: UserSession) -> None:
    """FR3.5. Running scans are unaffected: they belong to the worker, not the session."""
    sessions.end_session(uow, session)
    uow.commit()


def request_password_reset(uow: UnitOfWork, email: str) -> str:
    """FR2.7, FR2.8: the same message whether or not the email is registered."""
    settings = get_settings()
    user = users.by_email(uow, email.lower())
    if user is None:
        return RESET_SENT

    users.cancel_open_reset_tokens(uow, user.id)  # a new request cancels earlier links
    token = new_token()
    users.add_reset_token(
        uow,
        PasswordResetToken(
            user_id=user.id,
            token_hash=hash_token(token),
            expires_at=sessions.now() + timedelta(minutes=settings.reset_token_minutes),
        ),
    )
    uow.commit()
    link = f"{settings.frontend_url.rstrip('/')}/reset-password?token={token}"
    # Sent before responding: on serverless hosts (Vercel) work scheduled after the response
    # can be frozen with the instance, so a background task may never send the email.
    send_email(
        user.email,
        "Reset your CodeAudit password",
        f"Hi {user.full_name},\n\n"
        f"Use this link to set a new CodeAudit password. It works once and expires in "
        f"{settings.reset_token_minutes} minutes.\n\n{link}\n\n"
        "If you didn't ask for this, you can ignore this email.",
    )
    return RESET_SENT


def valid_reset_token(uow: UnitOfWork, token: str) -> PasswordResetToken:
    """E2.10, E2.11: an unused, uncancelled, unexpired link."""
    row = users.reset_token_by_hash(uow, hash_token(token))
    if row is None or row.used_at or row.cancelled or row.expires_at <= sessions.now():
        raise BusinessError(ErrorKind.GONE, "reset_link_expired", "This reset link has expired.")
    return row


def reset_password(uow: UnitOfWork, token: str, password: str) -> None:
    """FR2.9, E2.12: set the password, end all sessions and clear any login block."""
    row = valid_reset_token(uow, token)
    user = users.get(uow, row.user_id)
    assert user is not None
    user.password_hash = hash_password(password)
    user.failed_login_count = 0
    user.locked_until = None
    row.used_at = sessions.now()
    users.save(uow, user)
    users.save_reset_token(uow, row)
    sessions.end_all_sessions(uow, user.id)
    uow.commit()
