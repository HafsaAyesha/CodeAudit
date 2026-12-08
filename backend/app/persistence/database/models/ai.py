"""Provider keys, fix suggestions, LLM requests, validations and deliveries (SDS 3.5.7,
3.5.18 to 3.5.22)."""

import uuid
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.persistence.database.models.base import Base

PROVIDERS = ("GEMINI", "OPENAI", "ANTHROPIC")
FIX_STATUSES = ("GENERATING", "READY", "REJECTED", "FAILED")
LLM_OUTCOMES = (
    "SUCCESS",
    "TIMEOUT",
    "RATE_LIMITED",
    "AUTH_ERROR",
    "QUOTA_EXCEEDED",
    "UNUSABLE",
    "OTHER_ERROR",
)


class ProviderKey(Base):
    __tablename__ = "provider_keys"
    __table_args__ = (
        UniqueConstraint("user_id", "provider"),
        CheckConstraint("provider IN ('GEMINI', 'OPENAI', 'ANTHROPIC')", name="provider"),
        CheckConstraint("status IN ('VERIFIED', 'INVALID')", name="status"),
        # At most one default provider per user.
        Index(
            "uq_provider_keys_default",
            "user_id",
            unique=True,
            postgresql_where=text("is_default"),
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    provider: Mapped[str] = mapped_column(String(20), nullable=False)
    encrypted_key: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    key_last_four: Mapped[str] = mapped_column(String(4), nullable=False)
    status: Mapped[str] = mapped_column(String(10), nullable=False)
    is_default: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status_reason: Mapped[str | None] = mapped_column(Text)


class FixSuggestion(Base):
    """One AI fix for one finding of one scan. Retry and Request New Fix regenerate the same
    card; every attempt is kept as an LLMRequest."""

    __tablename__ = "fix_suggestions"
    __table_args__ = (UniqueConstraint("finding_id", "scan_id"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    project_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    finding_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("findings.id", ondelete="CASCADE"), nullable=False
    )
    scan_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("scans.id", ondelete="CASCADE"), nullable=False
    )
    provider: Mapped[str] = mapped_column(String(20), nullable=False)
    model: Mapped[str] = mapped_column(String(100), nullable=False)
    status: Mapped[str] = mapped_column(String(12), nullable=False, server_default="GENERATING")
    # The change as a unified diff of one file, plus the exact edit for applying it.
    diff: Mapped[str | None] = mapped_column(Text)
    edit: Mapped[dict | None] = mapped_column(JSONB)
    explanation: Mapped[str | None] = mapped_column(Text)
    failure_reason: Mapped[str | None] = mapped_column(Text)
    # KEY_INVALID | QUOTA: the card links to the AI Providers settings (FR9.3).
    failure_kind: Mapped[str | None] = mapped_column(String(20))
    approved: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    delivery_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("deliveries.id", ondelete="SET NULL")
    )
    generation: Mapped[int] = mapped_column(Integer, nullable=False, server_default="1")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    requests: Mapped[list["LLMRequest"]] = relationship(
        cascade="all, delete-orphan", passive_deletes=True, order_by="LLMRequest.id"
    )


class LLMRequest(Base):
    __tablename__ = "llm_requests"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    fix_suggestion_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("fix_suggestions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    provider: Mapped[str] = mapped_column(String(20), nullable=False)
    model: Mapped[str] = mapped_column(String(100), nullable=False)
    attempt: Mapped[int] = mapped_column(Integer, nullable=False)
    tokens_sent: Mapped[int | None] = mapped_column(Integer)
    tokens_received: Mapped[int | None] = mapped_column(Integer)
    response_time_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    outcome: Mapped[str] = mapped_column(String(20), nullable=False)
    error_message: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


VALIDATION_STAGES = ("PREPARING", "APPLYING", "ANALYSING", "DONE")
ACTIVE_VALIDATION_STATUSES = ("QUEUED", "RUNNING")


class Validation(Base):
    """One run that re-checks a set of fix suggestions together (FR9.8 to FR9.12, FR18.4)."""

    __tablename__ = "validations"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    project_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    scan_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("scans.id", ondelete="CASCADE"), nullable=False
    )
    status: Mapped[str] = mapped_column(String(12), nullable=False, server_default="QUEUED")
    current_stage: Mapped[str | None] = mapped_column(String(20))
    failure_reason: Mapped[str | None] = mapped_column(Text)
    queued_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    fixes: Mapped[list["ValidationFix"]] = relationship(
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="ValidationFix.fix_suggestion_id",
    )


class ValidationFix(Base):
    __tablename__ = "validation_fixes"

    validation_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("validations.id", ondelete="CASCADE"), primary_key=True
    )
    fix_suggestion_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("fix_suggestions.id", ondelete="CASCADE"), primary_key=True
    )
    verdict: Mapped[str | None] = mapped_column(String(20))  # PASSED | VALIDATION_FAILED
    verdict_reason: Mapped[str | None] = mapped_column(Text)
    target_resolved: Mapped[bool | None] = mapped_column(Boolean)
    new_findings: Mapped[list] = mapped_column(JSONB, nullable=False, server_default="[]")


class Delivery(Base):
    __tablename__ = "deliveries"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    project_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    type: Mapped[str] = mapped_column(String(20), nullable=False)  # PULL_REQUEST | PATCH
    branch_name: Mapped[str | None] = mapped_column(String(255))
    pr_title: Mapped[str | None] = mapped_column(String(255))
    pr_number: Mapped[int | None] = mapped_column(Integer)
    pr_url: Mapped[str | None] = mapped_column(Text)
    patch: Mapped[str | None] = mapped_column(Text)  # Patch only, so it can be downloaded again
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
