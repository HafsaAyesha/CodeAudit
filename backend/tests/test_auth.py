import re
from datetime import timedelta

from sqlalchemy import select

from app.models import PasswordResetToken, User, UserSession
from app.services.sessions import now
from tests.conftest import PASSWORD, login, register


def test_register_creates_account_with_hashed_password(client, db):
    response = register(client)
    assert response.status_code == 201
    assert response.json()["email"] == "sara@example.com"
    user = db.scalar(select(User))
    assert user.password_hash.startswith("$argon2")
    assert PASSWORD not in user.password_hash


def test_register_rejects_duplicate_email_case_insensitively(client):
    register(client)
    response = register(client, email="Sara@Example.com")
    assert response.status_code == 409
    assert (
        response.json()["detail"]["fields"]["email"] == "Email already registered. Please log in."
    )


def test_register_validates_fields(client):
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


def test_register_requires_letters_and_numbers(client):
    response = register(client, password="onlyletters")
    assert response.status_code == 422
    assert "letters and numbers" in response.json()["detail"]["fields"]["password"]


def test_register_rejects_mismatched_confirmation(client):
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


def test_login_sets_httponly_session_cookie_and_stores_only_hash(client, db):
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


def test_login_error_does_not_reveal_whether_email_exists(client):
    register(client)
    wrong_password = login(client, password="Wrong1234")
    unknown_email = login(client, email="nobody@example.com")
    assert wrong_password.status_code == unknown_email.status_code == 401
    assert wrong_password.json() == unknown_email.json()


def test_five_failures_lock_login_for_15_minutes(client, db):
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
    session = db.scalar(select(UserSession))
    session.expires_at = now() - timedelta(seconds=1)
    db.commit()
    response = user_client.get("/api/me")
    assert response.status_code == 401
    assert response.json()["detail"]["code"] == "session_expired"


def test_activity_extends_the_session(user_client, db):
    session = db.scalar(select(UserSession))
    session.expires_at = now() + timedelta(minutes=1)
    db.commit()
    user_client.get("/api/me")
    db.refresh(session)
    assert session.expires_at - now() > timedelta(minutes=59)


def test_logout_ends_the_session(user_client):
    assert user_client.post("/api/auth/logout").status_code == 204
    assert user_client.get("/api/me").status_code == 401


def _reset_token(outbox) -> str:
    return re.search(r"token=(\S+)", outbox[-1]["body"]).group(1)


def test_forgot_password_gives_same_answer_for_unknown_email(client, outbox):
    register(client)
    known = client.post("/api/auth/forgot-password", json={"email": "sara@example.com"})
    unknown = client.post("/api/auth/forgot-password", json={"email": "nobody@example.com"})
    assert known.status_code == unknown.status_code == 202
    assert known.json() == unknown.json()
    assert len(outbox) == 1 and outbox[0]["to"] == "sara@example.com"


def test_reset_password_flow_ends_sessions_and_clears_lock(user_client, outbox, db):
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


def test_reset_link_is_single_use(client, outbox):
    register(client)
    client.post("/api/auth/forgot-password", json={"email": "sara@example.com"})
    token = _reset_token(outbox)
    body = {"token": token, "password": "NewPass456", "confirm_password": "NewPass456"}
    assert client.post("/api/auth/reset-password", json=body).status_code == 200
    again = client.post("/api/auth/reset-password", json=body)
    assert again.status_code == 410
    assert again.json()["detail"]["message"] == "This reset link has expired."


def test_new_reset_request_cancels_earlier_links(client, outbox):
    register(client)
    client.post("/api/auth/forgot-password", json={"email": "sara@example.com"})
    first = _reset_token(outbox)
    client.post("/api/auth/forgot-password", json={"email": "sara@example.com"})
    assert client.get(f"/api/auth/reset-password/{first}").status_code == 410
    assert client.get(f"/api/auth/reset-password/{_reset_token(outbox)}").status_code == 200


def test_reset_link_expires_after_30_minutes(client, outbox, db):
    register(client)
    client.post("/api/auth/forgot-password", json={"email": "sara@example.com"})
    row = db.scalar(select(PasswordResetToken))
    assert timedelta(minutes=29) < row.expires_at - now() <= timedelta(minutes=30)
    row.expires_at = now() - timedelta(seconds=1)
    db.commit()
    assert client.get(f"/api/auth/reset-password/{_reset_token(outbox)}").status_code == 410
