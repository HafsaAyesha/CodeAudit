"""Module 1 authentication rules (FR1.3, FR2.3, FR2.4, FR2.8 to FR2.12, SEC-1 to SEC-3).

Password policy, duplicate emails, lockout after five failures, 60-minute idle sessions,
single-use 30-minute reset links, no account enumeration, cookie flags and access control.
Split from tests/integration/test_auth.py (test names unchanged).
"""

import re
from datetime import timedelta

from sqlalchemy import select

from app.business.services.authentication.sessions import now
from app.persistence.database.models import PasswordResetToken, User, UserSession
from tests.conftest import PASSWORD, login, register


def test_register_rejects_duplicate_email_case_insensitively(client):
    """ATC-70."""
    register(client)
    response = register(client, email="Sara@Example.com")
    assert response.status_code == 409
    assert (
        response.json()["detail"]["fields"]["email"] == "Email already registered. Please log in."
    )


def test_register_requires_letters_and_numbers(client):
    """ATC-71."""
    response = register(client, password="onlyletters")
    assert response.status_code == 422
    assert "letters and numbers" in response.json()["detail"]["fields"]["password"]


def test_register_rejects_mismatched_confirmation(client):
    """ATC-72."""
    response = client.post(
        "/api/auth/register",
        json={
            "full_name": "Sara",
            "email": "sara@example.com",
            "password": PASSWORD,
            "confirm_password": "Different123",
        },
    )
    assert response.status_code == 422
    assert response.json()["detail"]["fields"]["confirm_password"] == "Passwords do not match."


def test_login_error_does_not_reveal_whether_email_exists(client):
    """ATC-57."""
    register(client)
    wrong_password = login(client, password="Wrong1234")
    unknown_email = login(client, email="nobody@example.com")
    assert wrong_password.status_code == unknown_email.status_code == 401
    assert wrong_password.json() == unknown_email.json()


def test_five_failures_lock_login_for_15_minutes(client, db):
    """ATC-58."""
    register(client)
    for _ in range(4):
        assert login(client, password="Wrong1234").status_code == 401
    locked = login(client, password="Wrong1234")
    assert locked.status_code == 423
    assert "locked_until" in locked.json()["detail"]
    # Even the right password is refused while locked.
    assert login(client).status_code == 423
    user = db.scalar(select(User))
    remaining = user.locked_until - now()
    assert timedelta(minutes=14) < remaining <= timedelta(minutes=15)


def test_successful_login_resets_failure_count(client, db):
    """ATC-61."""
    register(client)
    for _ in range(4):
        login(client, password="Wrong1234")
    assert login(client).status_code == 200
    for _ in range(4):
        assert login(client, password="Wrong1234").status_code == 401


def test_protected_routes_require_a_session(client):
    response = client.get("/api/me")
    assert response.status_code == 401
    assert response.json()["detail"]["code"] == "not_authenticated"


def test_session_expires_after_60_idle_minutes(user_client, db):
    """ATC-62."""
    session = db.scalar(select(UserSession))
    session.expires_at = now() - timedelta(seconds=1)
    db.commit()
    response = user_client.get("/api/me")
    assert response.status_code == 401
    assert response.json()["detail"]["code"] == "session_expired"


def test_activity_extends_the_session(user_client, db):
    """ATC-63."""
    session = db.scalar(select(UserSession))
    session.expires_at = now() + timedelta(minutes=1)
    db.commit()
    user_client.get("/api/me")
    db.refresh(session)
    assert session.expires_at - now() > timedelta(minutes=59)


def _reset_token(outbox) -> str:
    return re.search(r"token=(\S+)", outbox[-1]["body"]).group(1)


def test_forgot_password_gives_same_answer_for_unknown_email(client, outbox):
    """ATC-65."""
    register(client)
    known = client.post("/api/auth/forgot-password", json={"email": "sara@example.com"})
    unknown = client.post("/api/auth/forgot-password", json={"email": "nobody@example.com"})
    assert known.status_code == unknown.status_code == 202
    assert known.json() == unknown.json()
    resets = [m for m in outbox if "reset" in m["subject"].lower()]
    assert len(resets) == 1 and resets[0]["to"] == "sara@example.com"


def test_reset_link_is_single_use(client, outbox):
    """ATC-66."""
    register(client)
    client.post("/api/auth/forgot-password", json={"email": "sara@example.com"})
    token = _reset_token(outbox)
    body = {"token": token, "password": "NewPass456", "confirm_password": "NewPass456"}
    assert client.post("/api/auth/reset-password", json=body).status_code == 200
    again = client.post("/api/auth/reset-password", json=body)
    assert again.status_code == 410
    assert again.json()["detail"]["message"] == "This reset link has expired."


def test_new_reset_request_cancels_earlier_links(client, outbox):
    """ATC-68."""
    register(client)
    client.post("/api/auth/forgot-password", json={"email": "sara@example.com"})
    first = _reset_token(outbox)
    client.post("/api/auth/forgot-password", json={"email": "sara@example.com"})
    assert client.get(f"/api/auth/reset-password/{first}").status_code == 410
    assert client.get(f"/api/auth/reset-password/{_reset_token(outbox)}").status_code == 200


def test_reset_link_expires_after_30_minutes(client, outbox, db):
    """ATC-67."""
    register(client)
    client.post("/api/auth/forgot-password", json={"email": "sara@example.com"})
    row = db.scalar(select(PasswordResetToken))
    assert timedelta(minutes=29) < row.expires_at - now() <= timedelta(minutes=30)
    row.expires_at = now() - timedelta(seconds=1)
    db.commit()
    assert client.get(f"/api/auth/reset-password/{_reset_token(outbox)}").status_code == 410


# Phase 3 (Module 1): remaining authentication paths.


PUBLIC_ROUTES = {
    ("POST", "/api/auth/register"),
    ("POST", "/api/auth/login"),
    ("POST", "/api/auth/forgot-password"),
    ("POST", "/api/auth/verify-email"),
    ("POST", "/api/auth/resend-verification"),
    ("GET", "/api/auth/reset-password/{token}"),
    ("POST", "/api/auth/reset-password"),
    ("GET", "/api/github/callback"),  # checks the session itself and redirects to Log In
    ("GET", "/api/health"),
    ("GET", "/api/health/ready"),
}


def _all_routes():
    from fastapi.routing import APIRoute

    from app.presentation.api.routers import (
        ai,
        auth,
        findings,
        github,
        health,
        llm_providers,
        local_repositories,
        me,
        projects,
        scans,
        uploads,
    )

    modules = (
        ai, auth, findings, github, health, llm_providers, local_repositories, me, projects, scans,
        uploads,
    )  # fmt: skip
    for module in modules:
        yield from (r for r in module.router.routes if isinstance(r, APIRoute))


def test_every_api_endpoint_except_the_public_ones_refuses_anonymous_requests(client):
    """ATC-64: FR2.4, SEC-1: checked against every route, so a new route can't be left open."""
    checked = 0
    for route in _all_routes():
        path = "/api" + route.path
        for method in route.methods - {"HEAD", "OPTIONS"}:
            if (method, path) in PUBLIC_ROUTES:
                continue
            url = re.sub(r"\{[^}]+\}", "1", path)
            response = client.request(method, url)
            assert response.status_code == 401, f"{method} {path} -> {response.status_code}"
            checked += 1
    assert checked > 40


def test_the_github_callback_sends_anonymous_visitors_to_log_in(client):
    response = client.get("/api/github/callback", follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"].endswith("/login")


def test_session_cookie_flags(client):
    register(client)
    cookie = login(client).headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=lax" in cookie and "path=/" in cookie


def test_session_cookie_is_secure_in_production(monkeypatch):
    from fastapi import Response

    from app.core.config import get_settings
    from app.presentation.dependencies.cookies import set_session_cookie

    monkeypatch.setattr(type(get_settings()), "is_production", property(lambda self: True))
    response = Response()
    set_session_cookie(response, "token")
    assert "secure" in response.headers["set-cookie"].lower()


def test_blank_password_is_a_form_error_not_a_failed_attempt(client, db):
    register(client)
    response = login(client, password="")
    assert response.status_code == 422
    assert response.json()["detail"]["fields"]["password"] == "Please enter your password."
    assert db.scalar(select(User)).failed_login_count == 0


def test_login_is_allowed_again_after_the_lock_ends(client, db):
    """ATC-60."""
    register(client)
    for _ in range(5):
        login(client, password="Wrong1234")
    user = db.scalar(select(User))
    user.locked_until = now() - timedelta(seconds=1)
    db.commit()
    assert login(client).status_code == 200


def test_login_while_locked_does_not_extend_the_lock(client, db):
    """ATC-59."""
    register(client)
    for _ in range(5):
        login(client, password="Wrong1234")
    first = db.scalar(select(User)).locked_until
    login(client, password="Wrong1234")
    db.expire_all()
    assert db.scalar(select(User)).locked_until == first


def test_unknown_reset_token_is_expired(client):
    assert client.get("/api/auth/reset-password/not-a-real-token").status_code == 410


def test_invalid_new_password_keeps_the_reset_link_usable(client, outbox):
    """ATC-69."""
    register(client)
    client.post("/api/auth/forgot-password", json={"email": "sara@example.com"})
    token = _reset_token(outbox)
    weak = client.post(
        "/api/auth/reset-password",
        json={"token": token, "password": "short", "confirm_password": "short"},
    )
    assert weak.status_code == 422
    mismatch = client.post(
        "/api/auth/reset-password",
        json={"token": token, "password": "NewPass123", "confirm_password": "NewPass124"},
    )
    assert mismatch.status_code == 422
    assert client.get(f"/api/auth/reset-password/{token}").status_code == 200


def test_reset_email_failure_still_gives_the_generic_answer(client, monkeypatch):
    """FR2.8: an SMTP failure must not reveal that the account exists."""
    import smtplib

    from app.core.config import get_settings

    register(client)
    settings = get_settings()
    monkeypatch.setattr(settings, "smtp_host", "smtp.invalid")

    class Broken:
        def __init__(self, *args, **kwargs):
            raise smtplib.SMTPConnectError(421, "down")

    monkeypatch.setattr(smtplib, "SMTP", Broken)
    known = client.post("/api/auth/forgot-password", json={"email": "sara@example.com"})
    unknown = client.post("/api/auth/forgot-password", json={"email": "omar@example.com"})
    assert known.status_code == unknown.status_code == 202
    assert known.json() == unknown.json()


def test_passwords_are_never_stored_in_plain_text(client, db, outbox):
    register(client)
    client.post("/api/auth/forgot-password", json={"email": "sara@example.com"})
    token = _reset_token(outbox)
    client.post(
        "/api/auth/reset-password",
        json={"token": token, "password": "NewPass123", "confirm_password": "NewPass123"},
    )
    user = db.scalar(select(User))
    assert "NewPass123" not in user.password_hash and user.password_hash.startswith("$argon2")
    row = db.scalar(select(PasswordResetToken))
    assert row.token_hash != token
