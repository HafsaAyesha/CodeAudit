"""Scans, analyser runs, coverage and findings (SDS 3.5.12 to 3.5.16)."""

import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.business.enums import ACTIVE_SCAN_STATUSES, SCAN_STAGES  # noqa: F401
from app.persistence.database.models.base import Base


class Scan(Base):
    __tablename__ = "scans"
    __table_args__ = (UniqueConstraint("project_id", "scan_number"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    project_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    scan_number: Mapped[int] = mapped_column(Integer, nullable=False)
    scan_type: Mapped[str] = mapped_column(String(20), nullable=False)  # FULL | DIFF_AWARE
    diff_mode: Mapped[str | None] = mapped_column(String(20))  # PULL_REQUEST | REVISIONS
    pr_number: Mapped[int | None] = mapped_column(Integer)
    base_revision: Mapped[str | None] = mapped_column(String(255))
    head_revision: Mapped[str | None] = mapped_column(String(255))
    # Branch name ("main") or "local:<id>": findings are tracked per source context.
    source_context: Mapped[str] = mapped_column(String(255), nullable=False)
    selected_analysers: Mapped[list[str]] = mapped_column(ARRAY(String(20)), nullable=False)
    config_snapshot: Mapped[dict] = mapped_column(JSONB, nullable=False)
    status: Mapped[str] = mapped_column(String(30), nullable=False, server_default="QUEUED")
    current_stage: Mapped[str | None] = mapped_column(String(30))
    failure_reason: Mapped[str | None] = mapped_column(Text)
    warnings: Mapped[list] = mapped_column(JSONB, nullable=False, server_default="[]")
    changed_file_count: Mapped[int | None] = mapped_column(Integer)
    summary: Mapped[dict | None] = mapped_column(JSONB)
    queued_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    analyser_runs: Mapped[list["AnalyserRun"]] = relationship(
        back_populates="scan",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="AnalyserRun.id",
    )


class AnalyserRun(Base):
    __tablename__ = "analyser_runs"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    scan_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("scans.id", ondelete="CASCADE"), nullable=False, index=True
    )
    analyser: Mapped[str] = mapped_column(String(20), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, server_default="NOT_RUN")
    duration_ms: Mapped[int | None] = mapped_column(Integer)
    error_message: Mapped[str | None] = mapped_column(Text)

    scan: Mapped[Scan] = relationship(back_populates="analyser_runs")


class ScanAnalyserCoverage(Base):
    __tablename__ = "scan_analyser_coverage"
    __table_args__ = (UniqueConstraint("scan_id", "analyser", "file_path"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    scan_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("scans.id", ondelete="CASCADE"), nullable=False
    )
    analyser: Mapped[str] = mapped_column(String(20), nullable=False)
    file_path: Mapped[str] = mapped_column(Text, nullable=False)
    coverage_status: Mapped[str] = mapped_column(String(20), nullable=False)
    rule_config_hash: Mapped[str | None] = mapped_column(Text)
    threshold_config_hash: Mapped[str | None] = mapped_column(Text)


class Finding(Base):
    __tablename__ = "findings"
    __table_args__ = (
        UniqueConstraint("project_id", "source_context", "fingerprint"),
        Index("ix_findings_project_status", "project_id", "status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    project_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    source_context: Mapped[str] = mapped_column(String(255), nullable=False)
    fingerprint: Mapped[str] = mapped_column(Text, nullable=False)
    analysers: Mapped[list[str]] = mapped_column(ARRAY(String(20)), nullable=False)
    rule_id: Mapped[str] = mapped_column(String(100), nullable=False)
    category: Mapped[str] = mapped_column(String(50), nullable=False)
    severity: Mapped[str] = mapped_column(String(10), nullable=False)
    file_path: Mapped[str] = mapped_column(Text, nullable=False)
    line_start: Mapped[int | None] = mapped_column(Integer)
    line_end: Mapped[int | None] = mapped_column(Integer)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    evidence: Mapped[dict] = mapped_column(JSONB, nullable=False, server_default="{}")
    confidence: Mapped[Decimal | None] = mapped_column(Numeric(4, 3))
    status: Mapped[str] = mapped_column(String(10), nullable=False, server_default="OPEN")
    first_scan_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("scans.id", ondelete="CASCADE"), nullable=False
    )
    last_scan_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("scans.id", ondelete="CASCADE"), nullable=False
    )
    fixed_in_scan_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("scans.id", ondelete="SET NULL")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class ScanFinding(Base):
    __tablename__ = "scan_findings"

    scan_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("scans.id", ondelete="CASCADE"), primary_key=True
    )
    finding_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("findings.id", ondelete="CASCADE"), primary_key=True
    )
    severity: Mapped[str] = mapped_column(String(10), nullable=False)
    evidence: Mapped[dict] = mapped_column(JSONB, nullable=False, server_default="{}")


class PrComment(Base):
    """A finding already posted to a Pull Request, so later scans of the PR don't repeat it."""

    __tablename__ = "pr_comments"
    __table_args__ = (
        UniqueConstraint("project_id", "pr_number", "finding_id"),
        # An inline review comment has its own id; a finding listed in the review body
        # shares the review's id. Exactly one of the two is stored (SDS 3.5.17).
        CheckConstraint(
            "num_nonnulls(github_comment_id, github_review_id) = 1", name="one_github_id"
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    project_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    pr_number: Mapped[int] = mapped_column(Integer, nullable=False)
    finding_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("findings.id", ondelete="CASCADE"), nullable=False
    )
    scan_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("scans.id", ondelete="CASCADE"), nullable=False
    )
    github_comment_id: Mapped[int | None] = mapped_column(BigInteger)
    github_review_id: Mapped[int | None] = mapped_column(BigInteger)
    posted_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
