"""Registration, email verification, login and password recovery (FR1, FR2; MK1, MK2.1 to MK2.3).

Business rules only: the routes turn the results into HTTP responses and cookies.
"""

import hmac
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
    new_code,
    new_token,
    verify_password,
)

INVALID_CREDENTIALS = "Invalid email or password."
EMAIL_TAKEN = "Email already registered. Please log in."
LOCKED = "Too many failed attempts. Try again later or reset your password."
NOT_VERIFIED = "Please verify your email first. Enter the code we sent you."
CODE_WRONG = "That code is not correct."
CODE_EXPIRED = "This code has expired. Request a new one."
CODE_SENT = "If this account still needs verifying, we've sent a new code."
VERIFIED = "Email verified. Please log in."
RESEND_WAIT = "Please wait a minute before requesting another code."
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
        code = _issue_code(user)
        users.save(uow, user)
        uow.commit()
    except DuplicateRecord as exc:  # concurrent registration with the same email
        raise _email_taken() from exc
    _send_code(user, code)
    return user


def _issue_code(user: User) -> str:
    """A fresh 6-digit code; only its hash is stored. Replaces any earlier code."""
    settings = get_settings()
    code = new_code()
    now = sessions.now()
    user.email_code_hash = hash_token(code)
    user.email_code_expires_at = now + timedelta(minutes=settings.email_code_minutes)
    user.email_code_attempts = 0
    user.email_code_sent_at = now
    return code


def _send_code(user: User, code: str) -> None:
    # Sent before responding, as for reset links (serverless hosts may freeze later work).
    minutes = get_settings().email_code_minutes
    send_email(
        user.email,
        "Your CodeAudit verification code",
        f"Hi {user.full_name},\n\n"
        f"Your CodeAudit verification code is {code}\n\n"
        f"Enter it on the Verify your email screen to finish creating your account. "
        f"It expires in {minutes} minutes.\n\n"
        "If you didn't create a CodeAudit account, you can ignore this email.",
    )


def verify_email(uow: UnitOfWork, email: str, code: str) -> str:
    """Mark the account verified when the emailed code matches, is unexpired and has tries left.

    Each wrong code uses one of the allowed tries; after the last one the code stops working
    and a new one must be requested. An unknown email gets the same answer as a wrong code.
    """
    settings = get_settings()
    user = users.by_email(uow, email.lower(), for_update=True)
    if user is None:
        raise BusinessError(
            ErrorKind.INVALID, "code_wrong", CODE_WRONG, fields={"code": CODE_WRONG}
        )
    if user.email_verified_at is not None:
        return VERIFIED
    now = sessions.now()
    if (
        user.email_code_hash is None
        or user.email_code_expires_at is None
        or user.email_code_expires_at <= now
    ):
        raise BusinessError(
            ErrorKind.GONE, "code_expired", CODE_EXPIRED, fields={"code": CODE_EXPIRED}
        )
    if not hmac.compare_digest(user.email_code_hash, hash_token(code.strip())):
        user.email_code_attempts = (user.email_code_attempts or 0) + 1
        left = settings.email_code_max_attempts - user.email_code_attempts
        if left <= 0:
            user.email_code_hash = None
            user.email_code_expires_at = None
        users.save(uow, user)
        uow.commit()
        if left <= 0:
            raise BusinessError(
                ErrorKind.GONE, "code_expired", CODE_EXPIRED, fields={"code": CODE_EXPIRED}
            )
        message = f"{CODE_WRONG} {left} {'try' if left == 1 else 'tries'} left."
        raise BusinessError(ErrorKind.INVALID, "code_wrong", message, fields={"code": message})
    user.email_verified_at = now
    user.email_code_hash = None
    user.email_code_expires_at = None
    user.email_code_attempts = 0
    users.save(uow, user)
    uow.commit()
    return VERIFIED


def resend_verification(uow: UnitOfWork, email: str) -> str:
    """Send a new code to an unverified account, at most once a minute."""
    settings = get_settings()
    user = users.by_email(uow, email.lower(), for_update=True)
    if user is None or user.email_verified_at is not None:
        return CODE_SENT
    now = sessions.now()
    if user.email_code_sent_at and (now - user.email_code_sent_at) < timedelta(
        seconds=settings.email_code_resend_seconds
    ):
        raise BusinessError(ErrorKind.INVALID, "resend_too_soon", RESEND_WAIT)
    code = _issue_code(user)
    users.save(uow, user)
    uow.commit()
    _send_code(user, code)
    return CODE_SENT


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

    if user.email_verified_at is None:
        # Right password, but the emailed code hasn't been entered yet. Not a failed attempt.
        if user.failed_login_count:
            user.failed_login_count = 0
            users.save(uow, user)
            uow.commit()
        raise BusinessError(ErrorKind.UNAUTHENTICATED, "email_not_verified", NOT_VERIFIED)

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
