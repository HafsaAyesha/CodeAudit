"""Starting scans and following their progress (MK6.2, MK7.1, MK7.2)."""

from fastapi import APIRouter, Depends

from app.business.entities import User
from app.business.services.projects.projects import owned_project
from app.business.services.scans import scans as scan_service
from app.business.transactions import UnitOfWork
from app.presentation.api.schemas.scans import PullRequestOut, ScanOut, StartScanIn, scan_out
from app.presentation.dependencies.auth import current_user
from app.presentation.dependencies.database import get_uow

router = APIRouter(prefix="/projects/{project_id}", tags=["scans"])


@router.get("/scan-options")
def scan_options(
    project_id: int, user: User = Depends(current_user), uow: UnitOfWork = Depends(get_uow)
):
    """What the Start Scan dialog may offer (E6.5, E6.9)."""
    return scan_service.scan_options(uow, owned_project(uow, user, project_id))


@router.post("/scans", status_code=201, response_model=ScanOut)
def start_scan(
    project_id: int,
    body: StartScanIn,
    user: User = Depends(current_user),
    uow: UnitOfWork = Depends(get_uow),
):
    project = owned_project(uow, user, project_id)
    view = scan_service.start_scan(
        uow,
        project,
        body.scan_type,
        body.analysers,
        body.diff_mode,
        body.pr_number,
        body.base,
        body.head,
    )
    return scan_out(view)


@router.get("/scans", response_model=list[ScanOut])
def scan_history(
    project_id: int,
    scan_type: str | None = None,
    status: str | None = None,
    user: User = Depends(current_user),
    uow: UnitOfWork = Depends(get_uow),
):
    """FR7.5 / FR7.6: newest first, filterable by type and status."""
    project = owned_project(uow, user, project_id)
    return [scan_out(v) for v in scan_service.history(uow, project, scan_type, status)]


@router.get("/scans/current", response_model=ScanOut | None)
def current_scan(
    project_id: int, user: User = Depends(current_user), uow: UnitOfWork = Depends(get_uow)
):
    """E7.6 / E7.7: the running scan, or else the latest one."""
    view = scan_service.current(uow, owned_project(uow, user, project_id))
    return scan_out(view) if view else None


@router.get("/scans/{scan_number}", response_model=ScanOut)
def get_scan(
    project_id: int,
    scan_number: int,
    user: User = Depends(current_user),
    uow: UnitOfWork = Depends(get_uow),
):
    project = owned_project(uow, user, project_id)
    return scan_out(scan_service.by_number(uow, project, scan_number))


@router.post("/scans/{scan_number}/run", response_model=ScanOut)
def run_scan(
    project_id: int,
    scan_number: int,
    user: User = Depends(current_user),
    uow: UnitOfWork = Depends(get_uow),
):
    """Run a queued scan in this request, on a server with no scan worker (JOB_RUNNER=request).

    Returns when the scan has ended (at most the scan time limit). 409 where a worker runs
    scans. A scan that has already started is returned as it is."""
    project = owned_project(uow, user, project_id)
    return scan_out(scan_service.run_queued(uow, project, scan_number))


@router.get("/pull-requests", response_model=list[PullRequestOut])
def pull_requests(
    project_id: int, user: User = Depends(current_user), uow: UnitOfWork = Depends(get_uow)
):
    """FR6.11: open Pull Requests whose base is the project's branch (E6.6)."""
    project = owned_project(uow, user, project_id)
    return [
        PullRequestOut(
            number=p.number,
            title=p.title,
            author=p.author,
            head_ref=p.head_ref,
            base_ref=p.base_ref,
            updated_at=p.updated_at,
        )
        for p in scan_service.pull_requests(uow, project)
    ]
