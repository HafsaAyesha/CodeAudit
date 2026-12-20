"""Module 1 unit tests (new): password hashing, opaque tokens, the password and name rules on the
request bodies, and session activity, each without the API or the database.

The same rules are also checked through the API in tests/business_rules/authentication and
tests/functional/authentication; these tests pin the helpers they are built on.
"""

import hashlib
from datetime import timedelta

import pytest
from pydantic import ValidationError

from app.business.entities import UserSession
from app.business.services.authentication.sessions import is_active, now
from app.persistence.security.hashing import (
    DUMMY_PASSWORD_HASH,
    hash_password,
    hash_token,
    needs_rehash,
    new_token,
    verify_password,
)
from app.presentation.api.schemas.auth import (
    PASSWORD_RULE,
    LoginIn,
    PasswordChangeIn,
    RegisterIn,
    ResetPasswordIn,
    check_name,
    check_password,
)

# ------------------------------------------------------------------ hashing (SEC-2)


def test_password_hash_is_argon2_and_never_the_password():
    """ATC-06."""
    hashed = hash_password("Secret123")
    assert hashed.startswith("$argon2")
    assert "Secret123" not in hashed


def test_same_password_gets_a_different_salted_hash():
    assert hash_password("Secret123") != hash_password("Secret123")


def test_verify_password_accepts_only_the_right_password():
    """ATC-07."""
    hashed = hash_password("Secret123")
    assert verify_password(hashed, "Secret123") is True
    assert verify_password(hashed, "Secret124") is False
    assert verify_password(hashed, "") is False


def test_verify_password_rejects_a_malformed_hash_instead_of_raising():
    assert verify_password("not-a-hash", "Secret123") is False


def test_fresh_hash_needs_no_rehash():
    assert needs_rehash(hash_password("Secret123")) is False


def test_dummy_hash_matches_no_ordinary_password():
    """FR2.3: the hash checked for unknown emails is real but accepts no user's password."""
    assert DUMMY_PASSWORD_HASH.startswith("$argon2")
    assert verify_password(DUMMY_PASSWORD_HASH, "Secret123") is False


# ------------------------------------------------------------------ tokens (SEC-3)


def test_tokens_are_url_safe_and_carry_256_bits():
    token = new_token()
    assert len(token) >= 43  # 32 random bytes in URL-safe base64
    assert set(token) <= set("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_")


def test_tokens_do_not_repeat():
    assert len({new_token() for _ in range(200)}) == 200


def test_only_the_sha256_of_a_token_is_stored():
    token = new_token()
    assert hash_token(token) == hashlib.sha256(token.encode()).hexdigest()
    assert hash_token(token) == hash_token(token)
    assert hash_token(token) != token


# ------------------------------------------------------------------ password and name rules (FR1.3)


@pytest.mark.parametrize(
    "password", ["Secret12", "abcdefg1", "1234567a", "Pass word 99", "a1" * 128]
)
def test_passwords_that_meet_the_rule(password):
    """ATC-01."""
    assert check_password(password) == password


@pytest.mark.parametrize(
    "password",
    ["Secre12", "abcdefgh", "12345678", "", "        "],
    ids=["seven-characters", "no-number", "no-letter", "empty", "spaces"],
)
def test_passwords_that_break_the_rule(password):
    """ATC-02."""
    with pytest.raises(ValueError, match=PASSWORD_RULE):
        check_password(password)


def test_password_longer_than_256_characters_is_refused():
    """ATC-03."""
    with pytest.raises(ValueError, match="too long"):
        check_password("a1" * 128 + "b")


def test_full_name_is_trimmed():
    assert check_name("  Sara Ahmed  ") == "Sara Ahmed"


@pytest.mark.parametrize(("name", "message"), [("   ", "required"), ("x" * 101, "at most 100")])
def test_invalid_full_names(name, message):
    """ATC-05."""
    with pytest.raises(ValueError, match=message):
        check_name(name)


def test_full_name_of_100_characters_is_accepted():
    """ATC-04."""
    assert check_name("x" * 100) == "x" * 100


# ------------------------------------------------------------------ request bodies


def _register(**overrides):
    body = {
        "full_name": "Sara Ahmed",
        "email": "Sara@Example.com",
        "password": "Secret123",
        "confirm_password": "Secret123",
    }
    return RegisterIn(**{**body, **overrides})


def test_register_body_lowercases_the_email():
    assert _register().email == "sara@example.com"


def test_register_body_requires_matching_passwords():
    with pytest.raises(ValidationError, match="Passwords do not match."):
        _register(confirm_password="Secret124")


def test_register_body_rejects_a_malformed_email():
    with pytest.raises(ValidationError):
        _register(email="sara-at-example.com")


def test_login_body_lowercases_the_email():
    assert LoginIn(email="SARA@example.com", password="x").email == "sara@example.com"


def test_login_body_treats_a_blank_password_as_a_form_error():
    """E2.3 counts failed attempts; a blank password is refused before any attempt."""
    with pytest.raises(ValidationError, match="Please enter your password."):
        LoginIn(email="sara@example.com", password="")


def test_reset_and_change_bodies_apply_the_password_rule_and_confirmation():
    with pytest.raises(ValidationError, match=PASSWORD_RULE):
        ResetPasswordIn(token="t", password="short1", confirm_password="short1")
    with pytest.raises(ValidationError, match="Passwords do not match."):
        ResetPasswordIn(token="t", password="NewPass456", confirm_password="NewPass457")
    with pytest.raises(ValidationError, match=PASSWORD_RULE):
        PasswordChangeIn(current_password="x", new_password="abcdefgh", confirm_password="abcdefgh")
    with pytest.raises(ValidationError, match="Passwords do not match."):
        PasswordChangeIn(
            current_password="x", new_password="NewPass456", confirm_password="NewPass457"
        )


# ------------------------------------------------------------------ session activity (FR2.4)


def _session(expires_in: timedelta, ended: bool = False) -> UserSession:
    ts = now()
    return UserSession(
        user_id=1,
        token_hash="h",
        last_activity_at=ts,
        expires_at=ts + expires_in,
        ended_at=ts if ended else None,
    )


def test_session_before_its_expiry_is_active():
    assert is_active(_session(timedelta(minutes=59))) is True


def test_expired_session_is_not_active():
    """ATC-08."""
    assert is_active(_session(timedelta(seconds=-1))) is False


def test_ended_session_is_not_active_even_before_expiry():
    assert is_active(_session(timedelta(minutes=59), ended=True)) is False
