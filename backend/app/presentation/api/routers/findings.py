"""Dashboard (MK6.1), Findings and Finding Details (MK8.1, MK8.2) and exports."""

from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.business.exceptions import BusinessError, ErrorKind
from app.business.rules.catalogue import ANALYSERS, RULES_BY_ID
from app.business.services.findings import findings as finding_service
from app.business.services.projects.projects import owned_project
from app.business.services.reports import exports as export_service
from app.persistence.database.models import ScanFinding, User
from app.persistence.database.session import get_db
from app.presentation.api.routers.scans import scan_out
from app.presentation.dependencies.auth import current_user

router = APIRouter(prefix="/projects/{project_id}", tags=["findings"])


def filters_from(
    severity: list[str] = Query(default=[]),
    category: list[str] = Query(default=[]),
    file: str | None = None,
    analyser: list[str] = Query(default=[]),
    status: list[str] = Query(default=[]),
    sort: str = "severity",
    order: Literal["asc", "desc"] = "asc",
) -> finding_service.Filters:
    if sort not in finding_service.SORT_KEYS:
        raise BusinessError(ErrorKind.INVALID, "validation_error", f"Cannot sort by {sort}.")
    return finding_service.Filters(severity, category, file, analyser, status, sort, order)


@router.get("/dashboard")
def dashboard(project_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    project = owned_project(db, user, project_id)
    data = finding_service.dashboard(db, project)
    return {
        **data,
        "latest_scan": scan_out(data["latest_scan"]) if data["latest_scan"] else None,
        "active_scan": scan_out(data["active_scan"]) if data["active_scan"] else None,
        "recent_scans": [scan_out(s) for s in data["recent_scans"]],
    }


@router.get("/findings")
def list_findings(
    project_id: int,
    scan: int | None = None,
    filters: finding_service.Filters = Depends(filters_from),
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    """FR8.1 to FR8.4: one completed scan's findings, filtered and sorted."""
    project = owned_project(db, user, project_id)
    selected = finding_service.resolve_scan(db, project, scan)
    rows = finding_service.scan_rows(db, selected)
    shown = finding_service.apply_filters(rows, filters)
    completed = finding_service.completed_scans(db, project.id)
    return {
        "scan": scan_out(selected),
        "is_latest": completed[0].id == selected.id,
        "scans": [
            {
                "scan_number": s.scan_number,
                "scan_type": s.scan_type,
                "head_revision": s.head_revision,
                "finished_at": s.finished_at,
            }
            for s in completed
        ],
        "total": len(rows),
        "count": len(shown),
        "facets": {
            "categories": sorted({r.finding.category for r in rows}),
            "files": sorted({r.finding.file_path for r in rows}),
            "analysers": [a for a in ANALYSERS if any(a in r.finding.analysers for r in rows)],
        },
        "architecture_ran": export_service.architecture_ran(selected),
        "items": finding_service.rows_out(db, shown),
    }


@router.get("/findings/{finding_id}")
def finding_detail(
    project_id: int,
    finding_id: UUID,
    scan: int | None = None,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    """FR8.12 to FR8.14: location, code, evidence per analyser and status history."""
    project = owned_project(db, user, project_id)
    finding = finding_service.owned_finding(db, project, finding_id)
    evidence = finding.evidence
    severity = finding.severity
    if scan is not None:
        selected = finding_service.resolve_scan(db, project, scan)
        sf = db.scalar(
            select(ScanFinding).where(
                ScanFinding.scan_id == selected.id, ScanFinding.finding_id == finding.id
            )
        )
        if sf is not None:
            evidence, severity = sf.evidence, sf.severity
    row = finding_service.Row(finding, severity, evidence, True)
    out = finding_service.rows_out(db, [row])[0]
    numbers = finding_service.scan_numbers(db, {finding.last_scan_id})
    rule = RULES_BY_ID.get(finding.rule_id)
    return {
        **out,
        "rule_description": rule.description if rule else None,
        "default_severity": rule.severity if rule else None,
        "evidence": evidence,
        "last_scan_number": numbers.get(finding.last_scan_id),
    }


class StatusIn(BaseModel):
    finding_ids: list[UUID]
    status: Literal["IGNORED", "OPEN"]


@router.post("/findings/status")
def change_status(
    project_id: int,
    body: StatusIn,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    project = owned_project(db, user, project_id)
    changed = finding_service.set_status(db, project, body.finding_ids, body.status)
    word = "ignored" if body.status == "IGNORED" else "reopened"
    n = len(changed)
    return {
        "message": f"{n} finding{'s' if n != 1 else ''} {word}.",
        "finding_ids": [str(f.id) for f in changed],
        "status": body.status,
    }


@router.get("/exports")
def export(
    project_id: int,
    content: Literal["findings", "quality", "architecture", "summary"],
    format: Literal["csv", "json"],
    scan: int | None = None,
    filters: finding_service.Filters = Depends(filters_from),
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    """FR8.9 to FR8.11: a downloadable CSV or JSON file."""
    project = owned_project(db, user, project_id)
    selected = finding_service.resolve_scan(db, project, scan)
    filename, media_type, body = export_service.build(
        db, project, selected, content, format, filters
    )
    return Response(
        content=body,
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
