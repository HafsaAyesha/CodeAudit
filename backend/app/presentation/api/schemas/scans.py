"""Request and response bodies for scans."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from app.business.services.scans.scans import ScanView


class StartScanIn(BaseModel):
    scan_type: Literal["FULL", "DIFF_AWARE"] = "FULL"
    analysers: list[str]
    diff_mode: Literal["PULL_REQUEST", "REVISIONS"] | None = None
    pr_number: int | None = None
    base: str | None = Field(default=None, max_length=255)
    head: str | None = Field(default=None, max_length=255)


class AnalyserRunOut(BaseModel):
    analyser: str
    status: str
    duration_ms: int | None
    error_message: str | None


class ScanOut(BaseModel):
    id: int
    diff: dict | None = None
    scan_number: int
    scan_type: str
    diff_mode: str | None
    pr_number: int | None
    base_revision: str | None
    head_revision: str | None
    source_context: str
    selected_analysers: list[str]
    status: str
    current_stage: str | None
    failure_reason: str | None
    warnings: list
    changed_file_count: int | None
    summary: dict | None
    queued_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    analyser_runs: list[AnalyserRunOut]


def scan_out(view: ScanView) -> ScanOut:
    scan = view.scan
    return ScanOut(
        **{k: getattr(scan, k) for k in ScanOut.model_fields if k not in ("analyser_runs", "diff")},
        diff=(scan.config_snapshot or {}).get("diff"),
        analyser_runs=[
            AnalyserRunOut(
                analyser=r.analyser,
                status=r.status,
                duration_ms=r.duration_ms,
                error_message=r.error_message,
            )
            for r in view.runs
        ],
    )


class PullRequestOut(BaseModel):
    number: int
    title: str
    author: str | None
    head_ref: str
    base_ref: str
    updated_at: str | None
