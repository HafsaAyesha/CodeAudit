"""Users, sessions and password reset tokens (Module 1).

Plain data returned by the persistence layer; no ORM state, no behaviour."""

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID


@dataclass(kw_only=True)
class User:
    id: int | None = None
    full_name: str | None = None
    email: str | None = None
    password_hash: str | None = None
    failed_login_count: int | None = None
    locked_until: datetime | None = None
    theme: str | None = None
    default_findings_filters: dict | None = None
    email_verified_at: datetime | None = None
    email_code_hash: str | None = None
    email_code_expires_at: datetime | None = None
    email_code_attempts: int | None = None
    email_code_sent_at: datetime | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None


@dataclass(kw_only=True)
class UserSession:
    id: UUID | None = None
    user_id: int | None = None
    token_hash: str | None = None
    created_at: datetime | None = None
    last_activity_at: datetime | None = None
    expires_at: datetime | None = None
    ended_at: datetime | None = None


@dataclass(kw_only=True)
class PasswordResetToken:
    id: int | None = None
    user_id: int | None = None
    token_hash: str | None = None
    created_at: datetime | None = None
    expires_at: datetime | None = None
    used_at: datetime | None = None
    cancelled: bool | None = None
