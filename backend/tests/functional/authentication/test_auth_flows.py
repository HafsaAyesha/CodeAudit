"""Module 1 authentication flows through the API: register, log in, log out and password reset.

Split from tests/integration/test_auth.py (test names unchanged). The SRS rules these flows
enforce (lockout, session expiry, reset-link limits, no account enumeration) are in
tests/business_rules/authentication/test_auth_rules.py.
"""

import re

from sqlalchemy import select

from app.persistence.database.models import User, UserSession
from tests.conftest import PASSWORD, login, register


def test_register_creates_account_with_hashed_password(client, db):
    """ATC-31."""
    response = register(client)
    assert response.status_code == 201
    assert response.json()["email"] == "sara@example.com"
    user = db.scalar(select(User))
    assert user.password_hash.startswith("$argon2")
    assert PASSWORD not in user.password_hash


def test_register_validates_fields(client):
    """ATC-32."""
    response = client.post(
        "/api/auth/register",
        json={
            "full_name": " ",
            "email": "not-an-email",
            "password": "short",
            "confirm_password": "short",
        },
    )
    assert response.status_code == 422
    fields = response.json()["detail"]["fields"]
    assert set(fields) == {"full_name", "email", "password"}
    assert fields["email"] == "Please enter a valid email address."


def test_login_sets_httponly_session_cookie_and_stores_only_hash(client, db):
    """ATC-33."""
    register(client)
    response = login(client)
    assert response.status_code == 200
    cookie = response.headers["set-cookie"]
    assert "codeaudit_session=" in cookie
    assert "HttpOnly" in cookie
    assert "SameSite=lax" in cookie
    token = client.cookies["codeaudit_session"]
    stored = db.scalar(select(UserSession))
    assert stored.token_hash != token and len(stored.token_hash) == 64
    assert client.get("/api/me").json()["full_name"] == "Sara Ahmed"


def test_login_rotates_session_id(client):
    register(client)
    login(client)
    first = client.cookies["codeaudit_session"]
    login(client)
    assert client.cookies["codeaudit_session"] != first


def test_logout_ends_the_session(user_client):
    """ATC-34."""
    assert user_client.post("/api/auth/logout").status_code == 204
    assert user_client.get("/api/me").status_code == 401


def _reset_token(outbox) -> str:
    return re.search(r"token=(\S+)", outbox[-1]["body"]).group(1)


def test_reset_password_flow_ends_sessions_and_clears_lock(user_client, outbox, db):
    """ATC-35."""
    for _ in range(5):
        login(user_client, password="Wrong1234")
    user_client.post("/api/auth/forgot-password", json={"email": "sara@example.com"})
    token = _reset_token(outbox)
    assert user_client.get(f"/api/auth/reset-password/{token}").json() == {"valid": True}

    response = user_client.post(
        "/api/auth/reset-password",
        json={"token": token, "password": "NewPass456", "confirm_password": "NewPass456"},
    )
    assert response.status_code == 200
    assert user_client.get("/api/me").status_code == 401  # all sessions ended
    assert login(user_client, password=PASSWORD).status_code == 401
    assert login(user_client, password="NewPass456").status_code == 200  # lock cleared


def test_logout_clears_the_cookie_and_old_cookie_stays_invalid(client):
    register(client)
    login(client)
    old = client.cookies.get("codeaudit_session")
    assert old
    response = client.post("/api/auth/logout")
    assert response.status_code == 204
    assert "max-age=0" in response.headers["set-cookie"].lower()
    client.cookies.clear()
    client.cookies.set("codeaudit_session", old)
    assert client.get("/api/me").status_code == 401


def test_register_rejects_missing_and_malformed_bodies(client):
    assert client.post("/api/auth/register", json={}).status_code == 422
    malformed = client.post(
        "/api/auth/register", content=b"not json", headers={"Content-Type": "application/json"}
    )
    assert malformed.status_code == 422
    too_long = client.post(
        "/api/auth/register",
        json={
            "full_name": "x" * 101,
            "email": "sara@example.com",
            "password": PASSWORD,
            "confirm_password": PASSWORD,
        },
    )
    assert too_long.status_code == 422
    assert "full_name" in too_long.json()["detail"]["fields"]


def test_register_handles_a_concurrent_duplicate(client, db, monkeypatch):
    """Two sign-ups racing past the duplicate check: the database's unique email decides."""
    from sqlalchemy.orm import Session

    register(client)
    real_scalar = Session.scalar
    calls = {"n": 0}

    def scalar(self, statement, *args, **kwargs):
        calls["n"] += 1
        if calls["n"] == 1:
            return None  # the duplicate check misses the other request's row
        return real_scalar(self, statement, *args, **kwargs)

    monkeypatch.setattr(Session, "scalar", scalar)
    response = register(client)
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "email_taken"


def test_invalid_email_format_on_login(client):
    response = client.post("/api/auth/login", json={"email": "sara@", "password": PASSWORD})
    assert response.status_code == 422
    assert response.json()["detail"]["fields"]["email"] == "Please enter a valid email address."
