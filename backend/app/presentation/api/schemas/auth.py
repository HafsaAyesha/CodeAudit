"""Request and response bodies for authentication and profile endpoints."""

import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator, model_validator

PASSWORD_RULE = "At least 8 characters, with letters and numbers"


def check_password(value: str) -> str:
    """FR1.3: at least 8 characters, including letters and numbers."""
    if len(value) < 8 or not re.search(r"[A-Za-z]", value) or not re.search(r"\d", value):
        raise ValueError(PASSWORD_RULE)
    if len(value) > 256:
        raise ValueError("Password is too long")
    return value


def check_name(value: str) -> str:
    value = value.strip()
    if not value:
        raise ValueError("Full name is required")
    if len(value) > 100:
        raise ValueError("Full name must be at most 100 characters")
    return value


class RegisterIn(BaseModel):
    full_name: str
    email: EmailStr
    password: str
    confirm_password: str

    _name = field_validator("full_name")(check_name)
    _password = field_validator("password")(check_password)

    @field_validator("email")
    @classmethod
    def _lower(cls, v: str) -> str:
        return v.lower()

    @model_validator(mode="after")
    def _match(self) -> "RegisterIn":
        if self.password != self.confirm_password:
            raise ValueError("Passwords do not match.")
        return self


class LoginIn(BaseModel):
    email: EmailStr
    password: str = Field(max_length=256)

    @field_validator("email")
    @classmethod
    def _lower(cls, v: str) -> str:
        return v.lower()

    @field_validator("password")
    @classmethod
    def _present(cls, v: str) -> str:
        # A blank password is a form error, not a failed attempt (E2.3 counts attempts).
        if not v:
            raise ValueError("Please enter your password.")
        return v


class ForgotPasswordIn(BaseModel):
    email: EmailStr


class VerifyEmailIn(BaseModel):
    email: EmailStr
    code: str = Field(min_length=1, max_length=12)


class ResendVerificationIn(BaseModel):
    email: EmailStr


class ResetPasswordIn(BaseModel):
    token: str = Field(max_length=200)
    password: str
    confirm_password: str

    _password = field_validator("password")(check_password)

    @model_validator(mode="after")
    def _match(self) -> "ResetPasswordIn":
        if self.password != self.confirm_password:
            raise ValueError("Passwords do not match.")
        return self


class ProfileUpdateIn(BaseModel):
    full_name: str
    email: EmailStr
    current_password: str | None = None

    _name = field_validator("full_name")(check_name)

    @field_validator("email")
    @classmethod
    def _lower(cls, v: str) -> str:
        return v.lower()


class PasswordChangeIn(BaseModel):
    current_password: str
    new_password: str
    confirm_password: str

    _password = field_validator("new_password")(check_password)

    @model_validator(mode="after")
    def _match(self) -> "PasswordChangeIn":
        if self.new_password != self.confirm_password:
            raise ValueError("Passwords do not match.")
        return self


Severity = Literal["CRITICAL", "HIGH", "MEDIUM", "LOW"]
FindingStatus = Literal["OPEN", "IGNORED", "FIXED"]


class FindingsFilters(BaseModel):
    severity: list[Severity] = []
    status: list[FindingStatus] = []


class SettingsIn(BaseModel):
    theme: Literal["LIGHT", "DARK", "SYSTEM"]
    default_findings_filters: FindingsFilters


class DeleteAccountIn(BaseModel):
    password: str


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    full_name: str
    email: str
    theme: str
    default_findings_filters: FindingsFilters | None
