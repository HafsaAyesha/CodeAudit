"""Starting scans and following their progress (MK6.2, MK7.1, MK7.2)."""

from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.business.exceptions import BusinessError, ErrorKind
from app.business.rules.catalogue import ANALYSER_NAMES, ANALYSERS
from app.business.rules.registry import availability
from app.business.services.projects.projects import owned_project
from app.business.services.repositories import github_connections
from app.business.services.scans import scans as scan_service
from app.persistence.database.models import ArchitectureLayer, Scan, User
from app.persistence.database.session import get_db
from app.persistence.github import client as github
from app.presentation.dependencies.auth import current_user

router = APIRouter(prefix="/projects/{project_id}", tags=["scans"])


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


def scan_out(scan: Scan) -> ScanOut:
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
            for r in scan.analyser_runs
        ],
    )


@router.get("/scan-options")
def scan_options(
    project_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)
):
    """What the Start Scan dialog may offer (E6.5, E6.9)."""
    project = owned_project(db, user, project_id)
    available = availability()
    has_layers = db.scalar(
        select(ArchitectureLayer.id).where(ArchitectureLayer.project_id == project.id)
    )
    return {
        "analysers": [
            {
                "id": a,
                "name": ANALYSER_NAMES[a],
                "enabled": a in project.configuration.enabled_analysers,
                "available": available[a][0],
                "unavailable_reason": available[a][1],
            }
            for a in ANALYSERS
        ],
        # LI-7: diff-aware scans and PR comments are for GitHub projects only.
        "diff_aware_supported": project.source_type == "GITHUB",
        "pr_comments_enabled": project.source_type == "GITHUB"
        and project.configuration.pr_comments_enabled,
        "has_layers": has_layers is not None,
        "active_scan": scan_service.active_scan(db, project.id) is not None,
    }


@router.post("/scans", status_code=201, response_model=ScanOut)
def start_scan(
    project_id: int,
    body: StartScanIn,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    project = owned_project(db, user, project_id)
    diff = None
    if body.scan_type == "DIFF_AWARE":
        # GitHub is asked before the project row is locked for creating the scan.
        diff = scan_service.resolve_diff(
            db, project, body.diff_mode, body.pr_number, body.base, body.head
        )
    elif project.source_type == "GITHUB":
        scan_service.require_github_repository(db, project)  # FR3.11, checked again in the worker
    scan = scan_service.create_scan(db, project, body.analysers, diff)
    scan_service.enqueue(scan.id)
    db.refresh(scan)
    return scan_out(scan)


@router.get("/scans", response_model=list[ScanOut])
def scan_history(
    project_id: int,
    scan_type: str | None = None,
    status: str | None = None,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    """FR7.5 / FR7.6: newest first, filterable by type and status."""
    project = owned_project(db, user, project_id)
    scan_service.active_scan(db, project.id)  # expire stale scans first
    stmt = (
        select(Scan)
        .where(Scan.project_id == project.id)
        .options(selectinload(Scan.analyser_runs))
        .order_by(Scan.scan_number.desc())
    )
    if scan_type:
        stmt = stmt.where(Scan.scan_type == scan_type)
    if status:
        stmt = stmt.where(Scan.status == status)
    return [scan_out(s) for s in db.scalars(stmt).all()]


@router.get("/scans/current", response_model=ScanOut | None)
def current_scan(
    project_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)
):
    """E7.6 / E7.7: the running scan, or else the latest one."""
    project = owned_project(db, user, project_id)
    scan = scan_service.active_scan(db, project.id) or scan_service.latest_scan(db, project.id)
    return scan_out(scan) if scan else None


@router.get("/scans/{scan_number}", response_model=ScanOut)
def get_scan(
    project_id: int,
    scan_number: int,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    project = owned_project(db, user, project_id)
    scan = db.scalar(
        select(Scan).where(Scan.project_id == project.id, Scan.scan_number == scan_number)
    )
    if scan is None:
        raise BusinessError(ErrorKind.NOT_FOUND, "not_found", "Scan not found.")
    return scan_out(scan)


class PullRequestOut(BaseModel):
    number: int
    title: str
    author: str | None
    head_ref: str
    base_ref: str
    updated_at: str | None


@router.get("/pull-requests", response_model=list[PullRequestOut])
def pull_requests(
    project_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)
):
    """FR6.11: open Pull Requests whose base is the project's branch (E6.6)."""
    project = owned_project(db, user, project_id)
    if project.source_type != "GITHUB":
        raise BusinessError(
            ErrorKind.INVALID, "validation_error", "Available for GitHub projects only."
        )
    conn = github_connections.connection(db, user)
    if conn is None or conn.status != "CONNECTED":
        raise BusinessError(ErrorKind.CONFLICT, "github_invalid", "GitHub authorization required.")
    try:
        repo = github.ensure_repository(
            conn.installation_id, project.github_repo_full_name or "", project.github_repo_id
        )
        pulls = github.list_pull_requests(
            conn.installation_id, repo.full_name, project.branch or ""
        )
    except github.GitHubError as exc:
        raise github_connections.failure(db, conn, exc) from exc
    return [
        PullRequestOut(
            number=p.number,
            title=p.title,
            author=p.author,
            head_ref=p.head_ref,
            base_ref=p.base_ref,
            updated_at=p.updated_at,
        )
        for p in pulls
    ]
