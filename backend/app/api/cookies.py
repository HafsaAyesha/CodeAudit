"""The session cookie (HTTP detail of FR2.3, kept out of the services)."""

from fastapi import Response

from app.core.config import get_settings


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
