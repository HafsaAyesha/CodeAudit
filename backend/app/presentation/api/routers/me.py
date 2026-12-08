"""Profile and application settings for the signed-in user (MK3.1).

HTTP only: each route validates its body, calls business.services.profile.profile and
shapes the response.
"""

from fastapi import APIRouter, Depends, Response
from sqlalchemy.orm import Session

from app.business.services.profile import profile
from app.persistence.database.models import User
from app.persistence.database.session import get_db
from app.presentation.api.schemas.auth import (
    DeleteAccountIn,
    PasswordChangeIn,
    ProfileUpdateIn,
    SettingsIn,
    UserOut,
)
from app.presentation.dependencies.auth import AuthContext, current_user, get_auth
from app.presentation.dependencies.cookies import clear_session_cookie

router = APIRouter(prefix="/me", tags=["profile"])


@router.get("", response_model=UserOut)
def get_me(user: User = Depends(current_user)) -> User:
    """FR3.1."""
    return user


@router.put("", response_model=UserOut)
def update_profile(
    body: ProfileUpdateIn, user: User = Depends(current_user), db: Session = Depends(get_db)
) -> User:
    """FR3.2."""
    return profile.update_profile(db, user, body.full_name, body.email, body.current_password)


@router.post("/password", status_code=204)
def change_password(
    body: PasswordChangeIn, auth: AuthContext = Depends(get_auth), db: Session = Depends(get_db)
) -> None:
    """FR3.3."""
    profile.change_password(db, auth.user, auth.session, body.current_password, body.new_password)


@router.put("/settings", response_model=UserOut)
def update_settings(
    body: SettingsIn, user: User = Depends(current_user), db: Session = Depends(get_db)
) -> User:
    """FR3.4."""
    return profile.update_settings(db, user, body.theme, body.default_findings_filters.model_dump())


@router.get("/running-jobs")
def running_jobs(user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    """E3.8."""
    return {"running": profile.has_running_work(db, user)}


@router.post("/delete", status_code=204)
def delete_me(
    body: DeleteAccountIn,
    response: Response,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
) -> None:
    """FR3.6."""
    profile.delete_own_account(db, user, body.password)
    clear_session_cookie(response)
