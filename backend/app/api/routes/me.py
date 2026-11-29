"""Profile and application settings for the signed-in user (MK3.1)."""

from fastapi import APIRouter, Depends, Response
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.deps import AuthContext, current_user, get_auth
from app.api.routes.auth import clear_session_cookie
from app.core.db import get_db
from app.core.errors import ApiError
from app.core.security import hash_password, verify_password
from app.models import User
from app.schemas.auth import (
    DeleteAccountIn,
    PasswordChangeIn,
    ProfileUpdateIn,
    SettingsIn,
    UserOut,
)
from app.services import sessions
from app.services.accounts import account_has_running_work, delete_account

router = APIRouter(prefix="/me", tags=["profile"])


@router.get("", response_model=UserOut)
def get_me(user: User = Depends(current_user)) -> User:
    return user


@router.put("", response_model=UserOut)
def update_profile(
    body: ProfileUpdateIn, user: User = Depends(current_user), db: Session = Depends(get_db)
) -> User:
    """FR3.2. Changing the email requires the current password."""
    if body.email != user.email:
        if not body.current_password or not verify_password(
            user.password_hash, body.current_password
        ):
            raise ApiError(
                400,
                "wrong_password",
                "Enter your current password to change your email.",
                fields={"current_password": "Current password is incorrect."},
            )
        if db.scalar(select(User.id).where(User.email == body.email, User.id != user.id)):
            raise ApiError(
                409,
                "email_taken",
                "Email already registered.",
                fields={"email": "Email already registered."},
            )
    user.full_name = body.full_name
    user.email = body.email
    try:
        db.commit()
    except IntegrityError as exc:  # another account took the email meanwhile
        db.rollback()
        raise ApiError(
            409,
            "email_taken",
            "Email already registered.",
            fields={"email": "Email already registered."},
        ) from exc
    return user


@router.post("/password", status_code=204)
def change_password(
    body: PasswordChangeIn, auth: AuthContext = Depends(get_auth), db: Session = Depends(get_db)
) -> None:
    """FR3.3. Other sessions are ended so a stolen session cannot outlive the change."""
    user = auth.user
    if not verify_password(user.password_hash, body.current_password):
        raise ApiError(
            400,
            "wrong_password",
            "Current password is incorrect.",
            fields={"current_password": "Current password is incorrect."},
        )
    if verify_password(user.password_hash, body.new_password):
        raise ApiError(
            400,
            "same_password",
            "New password must differ from your current password.",
            fields={"new_password": "New password must differ from your current password."},
        )
    user.password_hash = hash_password(body.new_password)
    sessions.end_all_sessions(db, user.id, except_id=auth.session.id)
    db.commit()


@router.put("/settings", response_model=UserOut)
def update_settings(
    body: SettingsIn, user: User = Depends(current_user), db: Session = Depends(get_db)
) -> User:
    """FR3.4: theme and default findings filters."""
    user.theme = body.theme
    user.default_findings_filters = body.default_findings_filters.model_dump()
    db.commit()
    return user


WORK_RUNNING = "Wait for running jobs to finish before deleting your account."


@router.get("/running-jobs")
def running_jobs(user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    """E3.8: lets Delete Account say at once that deletion has to wait."""
    return {"running": account_has_running_work(db, user)}


@router.post("/delete", status_code=204)
def delete_me(
    body: DeleteAccountIn,
    response: Response,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
) -> None:
    """FR3.6: permanent deletion after password confirmation (E3.8 to E3.10)."""
    if account_has_running_work(db, user):
        raise ApiError(409, "work_running", WORK_RUNNING)
    if not verify_password(user.password_hash, body.password):
        raise ApiError(
            400,
            "wrong_password",
            "Password is incorrect.",
            fields={"password": "Password is incorrect."},
        )
    delete_account(db, user)
    clear_session_cookie(response)
