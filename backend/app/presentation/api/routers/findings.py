"""Dashboard (MK6.1), Findings and Finding Details (MK8.1, MK8.2) and exports."""

from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response

from app.business.entities import User
from app.business.exceptions import BusinessError, ErrorKind
from app.business.services.findings import findings as finding_service
from app.business.services.projects.projects import owned_project
from app.business.services.reports import exports as export_service
from app.business.transactions import UnitOfWork
from app.presentation.api.schemas.findings import StatusIn
from app.presentation.api.schemas.scans import scan_out
from app.presentation.dependencies.auth import current_user
from app.presentation.dependencies.database import get_uow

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
def dashboard(
    project_id: int, user: User = Depends(current_user), uow: UnitOfWork = Depends(get_uow)
):
    project = owned_project(uow, user, project_id)
    data = finding_service.dashboard(uow, project)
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
    uow: UnitOfWork = Depends(get_uow),
):
    """FR8.1 to FR8.4: one completed scan's findings, filtered and sorted."""
    project = owned_project(uow, user, project_id)
    page = finding_service.findings_page(uow, project, scan, filters)
    return {**page, "scan": scan_out(page["scan"])}


@router.get("/findings/{finding_id}")
def finding_detail(
    project_id: int,
    finding_id: UUID,
    scan: int | None = None,
    user: User = Depends(current_user),
    uow: UnitOfWork = Depends(get_uow),
):
    """FR8.12 to FR8.14: location, code, evidence per analyser and status history."""
    project = owned_project(uow, user, project_id)
    return finding_service.finding_detail(uow, project, finding_id, scan)


@router.post("/findings/status")
def change_status(
    project_id: int,
    body: StatusIn,
    user: User = Depends(current_user),
    uow: UnitOfWork = Depends(get_uow),
):
    project = owned_project(uow, user, project_id)
    changed = finding_service.set_status(uow, project, body.finding_ids, body.status)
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
    uow: UnitOfWork = Depends(get_uow),
):
    """FR8.9 to FR8.11: a downloadable CSV or JSON file."""
    project = owned_project(uow, user, project_id)
    selected = finding_service.resolve_scan(uow, project, scan)
    filename, media_type, body = export_service.build(
        uow, project, selected, content, format, filters
    )
    return Response(
        content=body,
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
