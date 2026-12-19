"""Registration, email verification, login, logout and password recovery (MK1, MK2.1 to MK2.3).

HTTP only: each route validates its body, calls business.services.authentication.auth and
shapes the response.
"""

from fastapi import APIRouter, Depends, Response

from app.business.entities import User
from app.business.services.authentication import auth as auth_service
from app.business.transactions import UnitOfWork
from app.presentation.api.schemas.auth import (
    ForgotPasswordIn,
    LoginIn,
    RegisterIn,
    ResendVerificationIn,
    ResetPasswordIn,
    UserOut,
    VerifyEmailIn,
)
from app.presentation.dependencies.auth import AuthContext, get_auth
from app.presentation.dependencies.cookies import clear_session_cookie, set_session_cookie
from app.presentation.dependencies.database import get_uow

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/register", status_code=201, response_model=UserOut)
def register(body: RegisterIn, uow: UnitOfWork = Depends(get_uow)) -> User:
    """FR1.1 to FR1.5. A verification code is emailed; the user enters it, then logs in."""
    return auth_service.register(uow, body.full_name, body.email, body.password)


@router.post("/verify-email")
def verify_email(body: VerifyEmailIn, uow: UnitOfWork = Depends(get_uow)) -> dict[str, str]:
    """Check the emailed 6-digit code and mark the account verified."""
    return {"message": auth_service.verify_email(uow, body.email, body.code)}


@router.post("/resend-verification", status_code=202)
def resend_verification(
    body: ResendVerificationIn, uow: UnitOfWork = Depends(get_uow)
) -> dict[str, str]:
    """Email a new verification code (at most once a minute)."""
    return {"message": auth_service.resend_verification(uow, body.email)}


@router.post("/login", response_model=UserOut)
def login(body: LoginIn, response: Response, uow: UnitOfWork = Depends(get_uow)) -> User:
    """FR2.3."""
    user, token = auth_service.login(uow, body.email, body.password)
    set_session_cookie(response, token)
    return user


@router.post("/logout", status_code=204)
def logout(
    response: Response, auth: AuthContext = Depends(get_auth), uow: UnitOfWork = Depends(get_uow)
) -> None:
    """FR3.5."""
    auth_service.logout(uow, auth.session)
    clear_session_cookie(response)


@router.post("/forgot-password", status_code=202)
def forgot_password(body: ForgotPasswordIn, uow: UnitOfWork = Depends(get_uow)) -> dict[str, str]:
    """FR2.8."""
    return {"message": auth_service.request_password_reset(uow, body.email)}


@router.get("/reset-password/{token}")
def check_reset_token(token: str, uow: UnitOfWork = Depends(get_uow)) -> dict[str, bool]:
    """E2.10 / E2.11: tell the reset screen whether to show the form."""
    auth_service.valid_reset_token(uow, token)
    return {"valid": True}


@router.post("/reset-password")
def reset_password(body: ResetPasswordIn, uow: UnitOfWork = Depends(get_uow)) -> dict[str, str]:
    """FR2.9."""
    auth_service.reset_password(uow, body.token, body.password)
    return {"message": "Password reset. Please log in."}
