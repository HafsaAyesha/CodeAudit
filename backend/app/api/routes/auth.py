"""Registration, login, logout and password recovery (MK1, MK2.1 to MK2.3)."""

from datetime import timedelta

from fastapi import APIRouter, Depends, Response
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.deps import AuthContext, get_auth
from app.core.config import get_settings
from app.core.db import get_db
from app.core.errors import ApiError
from app.core.security import (
    DUMMY_PASSWORD_HASH,
    hash_password,
    hash_token,
    needs_rehash,
    new_token,
    verify_password,
)
from app.models import PasswordResetToken, User
from app.schemas.auth import ForgotPasswordIn, LoginIn, RegisterIn, ResetPasswordIn, UserOut
from app.services import sessions
from app.services.email import send_email

router = APIRouter(prefix="/auth", tags=["auth"])

INVALID_CREDENTIALS = "Invalid email or password."


def set_session_cookie(response: Response, token: str) -> None:
    settings = get_settings()
    response.set_cookie(
        settings.session_cookie_name,
        token,
        httponly=True,
        secure=settings.is_production,
        samesite="lax",
        path="/",
        # No max-age: the server enforces idle expiry; the cookie lives for the browser session.
    )


def clear_session_cookie(response: Response) -> None:
    settings = get_settings()
    response.delete_cookie(settings.session_cookie_name, path="/")


@router.post("/register", status_code=201, response_model=UserOut)
def register(body: RegisterIn, db: Session = Depends(get_db)) -> User:
    """FR1.1 to FR1.5. The user then logs in (E1.5 redirects to Log In)."""
    if db.scalar(select(User.id).where(User.email == body.email)):
        raise ApiError(
            409,
            "email_taken",
            "Email already registered. Please log in.",
            fields={"email": "Email already registered. Please log in."},
        )
    user = User(
        full_name=body.full_name, email=body.email, password_hash=hash_password(body.password)
    )
    db.add(user)
    try:
        db.commit()
    except IntegrityError as exc:  # concurrent registration with the same email
        db.rollback()
        raise ApiError(
            409,
            "email_taken",
            "Email already registered. Please log in.",
            fields={"email": "Email already registered. Please log in."},
        ) from exc
    return user


@router.post("/login", response_model=UserOut)
def login(body: LoginIn, response: Response, db: Session = Depends(get_db)) -> User:
    """FR2.3: never reveal whether the email exists; lock for 15 min after 5 failures."""
    settings = get_settings()
    user = db.scalar(select(User).where(User.email == body.email).with_for_update())
    if user is None:
        verify_password(DUMMY_PASSWORD_HASH, body.password)  # equalise timing
        raise ApiError(401, "invalid_credentials", INVALID_CREDENTIALS)

    now = sessions.now()
    if user.locked_until and user.locked_until > now:
        raise ApiError(
            423,
            "locked",
            "Too many failed attempts. Try again later or reset your password.",
            locked_until=user.locked_until.isoformat(),
        )

    if not verify_password(user.password_hash, body.password):
        user.failed_login_count += 1
        if user.failed_login_count >= settings.login_max_failures:
            user.locked_until = now + timedelta(minutes=settings.login_lockout_minutes)
            user.failed_login_count = 0
            db.commit()
            raise ApiError(
                423,
                "locked",
                "Too many failed attempts. Try again later or reset your password.",
                locked_until=user.locked_until.isoformat(),
            )
        db.commit()
        raise ApiError(401, "invalid_credentials", INVALID_CREDENTIALS)

    user.failed_login_count = 0
    user.locked_until = None
    if needs_rehash(user.password_hash):
        user.password_hash = hash_password(body.password)
    token = sessions.create_session(db, user)  # a fresh id on every login (rotation)
    db.commit()
    set_session_cookie(response, token)
    return user


@router.post("/logout", status_code=204)
def logout(
    response: Response, auth: AuthContext = Depends(get_auth), db: Session = Depends(get_db)
) -> None:
    """FR3.5. Running scans are unaffected: they belong to the worker, not the session."""
    sessions.end_session(auth.session)
    db.commit()
    clear_session_cookie(response)


@router.post("/forgot-password", status_code=202)
def forgot_password(body: ForgotPasswordIn, db: Session = Depends(get_db)) -> dict[str, str]:
    """FR2.8: same response whether or not the email is registered."""
    settings = get_settings()
    message = (
        "If an account exists for this email, we've sent a reset link. It expires in 30 minutes."
    )
    user = db.scalar(select(User).where(User.email == body.email.lower()))
    if user is None:
        return {"message": message}

    # A new request cancels earlier links.
    db.execute(
        update(PasswordResetToken)
        .where(
            PasswordResetToken.user_id == user.id,
            PasswordResetToken.used_at.is_(None),
            PasswordResetToken.cancelled.is_(False),
        )
        .values(cancelled=True)
    )
    token = new_token()
    db.add(
        PasswordResetToken(
            user_id=user.id,
            token_hash=hash_token(token),
            expires_at=sessions.now() + timedelta(minutes=settings.reset_token_minutes),
        )
    )
    db.commit()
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
    return {"message": message}


def _valid_reset_token(db: Session, token: str) -> PasswordResetToken:
    row = db.scalar(
        select(PasswordResetToken)
        .where(PasswordResetToken.token_hash == hash_token(token))
        .with_for_update()
    )
    if row is None or row.used_at or row.cancelled or row.expires_at <= sessions.now():
        raise ApiError(410, "reset_link_expired", "This reset link has expired.")
    return row


@router.get("/reset-password/{token}")
def check_reset_token(token: str, db: Session = Depends(get_db)) -> dict[str, bool]:
    """E2.10 / E2.11: tell the reset screen whether to show the form."""
    _valid_reset_token(db, token)
    return {"valid": True}


@router.post("/reset-password")
def reset_password(body: ResetPasswordIn, db: Session = Depends(get_db)) -> dict[str, str]:
    """FR2.9: set the password, end all sessions and clear any login block."""
    row = _valid_reset_token(db, body.token)
    user = db.get(User, row.user_id)
    assert user is not None
    user.password_hash = hash_password(body.password)
    user.failed_login_count = 0
    user.locked_until = None
    row.used_at = sessions.now()
    sessions.end_all_sessions(db, user.id)
    db.commit()
    return {"message": "Password reset. Please log in."}
