"""Email verification at sign-up: a 6-digit code is emailed; login waits until it is entered."""

import re
from datetime import timedelta

from sqlalchemy import text

from app.persistence.database.session import get_engine
from tests.conftest import PASSWORD, login, register_unverified


def _code(outbox) -> str:
    return re.search(r"code is (\d{6})", outbox[-1]["body"]).group(1)


def _verify(client, code, email="sara@example.com"):
    return client.post("/api/auth/verify-email", json={"email": email, "code": code})


def test_sign_up_emails_a_code_and_login_waits_for_it(client, outbox, db):
    assert register_unverified(client).status_code == 201
    assert outbox[-1]["subject"] == "Your CodeAudit verification code"
    code = _code(outbox)
    stored = db.execute(text("SELECT email_code_hash FROM users")).scalar()
    assert stored and code not in stored  # only the hash is kept

    blocked = login(client)
    assert blocked.status_code == 401
    assert blocked.json()["detail"]["code"] == "email_not_verified"

    ok = _verify(client, code)
    assert ok.status_code == 200 and ok.json()["message"] == "Email verified. Please log in."
    assert login(client).status_code == 200
    # verifying again is harmless
    assert _verify(client, code).status_code == 200


def test_wrong_password_on_unverified_account_still_says_invalid(client, outbox):
    register_unverified(client)
    r = login(client, password="Wrong1234")
    assert r.json()["detail"]["code"] == "invalid_credentials"


def test_wrong_codes_count_down_then_the_code_stops_working(client, outbox):
    register_unverified(client)
    code = _code(outbox)
    wrong = "000000" if code != "000000" else "111111"
    for left in (4, 3, 2, 1):
        r = _verify(client, wrong)
        assert r.status_code == 422
        assert f"{left} {'try' if left == 1 else 'tries'} left" in r.json()["detail"]["message"]
    r = _verify(client, wrong)
    assert r.status_code == 410 and r.json()["detail"]["code"] == "code_expired"
    assert _verify(client, code).status_code == 410  # the right code no longer works either


def test_code_expires(client, outbox):
    register_unverified(client)
    code = _code(outbox)
    with get_engine().begin() as conn:
        conn.execute(text("UPDATE users SET email_code_expires_at = now() - interval '1 second'"))
    assert _verify(client, code).status_code == 410


def test_resend_waits_a_minute_and_replaces_the_code(client, outbox):
    register_unverified(client)
    first = _code(outbox)
    too_soon = client.post("/api/auth/resend-verification", json={"email": "sara@example.com"})
    assert too_soon.status_code == 422 and too_soon.json()["detail"]["code"] == "resend_too_soon"

    with get_engine().begin() as conn:
        conn.execute(
            text("UPDATE users SET email_code_sent_at = email_code_sent_at - :d"),
            {"d": timedelta(minutes=2)},
        )
    r = client.post("/api/auth/resend-verification", json={"email": "sara@example.com"})
    assert r.status_code == 202
    second = _code(outbox)
    if second != first:
        assert _verify(client, first).status_code == 422
    assert _verify(client, second).status_code == 200


def test_resend_and_verify_do_not_reveal_unknown_emails(client, outbox):
    r = client.post("/api/auth/resend-verification", json={"email": "nobody@example.com"})
    assert r.status_code == 202
    assert outbox == []
    r = _verify(client, "123456", email="nobody@example.com")
    assert r.status_code == 422 and r.json()["detail"]["code"] == "code_wrong"


def test_existing_style_registration_helper_still_logs_in(client):
    from tests.conftest import register

    assert register(client).status_code == 201
    assert login(client, password=PASSWORD).status_code == 200
