"""Scans, analyser runs, coverage and findings (Modules 7 and 13).

Plain data returned by the persistence layer; no ORM state, no behaviour."""

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from uuid import UUID


@dataclass(kw_only=True)
class Scan:
    id: int | None = None
    project_id: int | None = None
    scan_number: int | None = None
    scan_type: str | None = None
    diff_mode: str | None = None
    pr_number: int | None = None
    base_revision: str | None = None
    head_revision: str | None = None
    source_context: str | None = None
    selected_analysers: list | None = None
    config_snapshot: dict | None = None
    status: str | None = None
    current_stage: str | None = None
    failure_reason: str | None = None
    warnings: list | None = None
    changed_file_count: int | None = None
    summary: dict | None = None
    queued_at: datetime | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None


@dataclass(kw_only=True)
class AnalyserRun:
    id: int | None = None
    scan_id: int | None = None
    analyser: str | None = None
    status: str | None = None
    duration_ms: int | None = None
    error_message: str | None = None


@dataclass(kw_only=True)
class ScanAnalyserCoverage:
    id: int | None = None
    scan_id: int | None = None
    analyser: str | None = None
    file_path: str | None = None
    coverage_status: str | None = None
    rule_config_hash: str | None = None
    threshold_config_hash: str | None = None


@dataclass(kw_only=True)
class Finding:
    id: UUID | None = None
    project_id: int | None = None
    source_context: str | None = None
    fingerprint: str | None = None
    analysers: list | None = None
    rule_id: str | None = None
    category: str | None = None
    severity: str | None = None
    file_path: str | None = None
    line_start: int | None = None
    line_end: int | None = None
    message: str | None = None
    evidence: dict | None = None
    confidence: Decimal | None = None
    status: str | None = None
    first_scan_id: int | None = None
    last_scan_id: int | None = None
    fixed_in_scan_id: int | None = None
    updated_at: datetime | None = None


@dataclass(kw_only=True)
class ScanFinding:
    scan_id: int | None = None
    finding_id: UUID | None = None
    severity: str | None = None
    evidence: dict | None = None


@dataclass(kw_only=True)
class PrComment:
    id: int | None = None
    project_id: int | None = None
    pr_number: int | None = None
    finding_id: UUID | None = None
    scan_id: int | None = None
    # Exactly one is set: the inline review comment's id, or the id of the review whose
    # body lists the finding (SDS 3.5.17).
    github_comment_id: int | None = None
    github_review_id: int | None = None
    posted_at: datetime | None = None
