"""AI fixes, validation and delivery (MK9.1, MK9.2)."""

from fastapi import APIRouter, Depends
from fastapi.responses import Response

from app.business.entities import User
from app.business.exceptions import BusinessError, ErrorKind
from app.business.services.fixes import deliveries as delivery_service
from app.business.services.fixes import fixes as fix_service
from app.business.services.fixes import validations as validation_service
from app.business.services.projects.projects import owned_project
from app.business.transactions import UnitOfWork
from app.presentation.api.schemas.ai import ApproveIn, DeliveryIn, FixRequestIn, ValidateIn
from app.presentation.dependencies.auth import current_user
from app.presentation.dependencies.database import get_uow

router = APIRouter(tags=["ai"])


@router.get("/projects/{project_id}/fixes")
def list_fixes(
    project_id: int, user: User = Depends(current_user), uow: UnitOfWork = Depends(get_uow)
):
    project = owned_project(uow, user, project_id)
    return fix_service.listing(uow, project)


@router.post("/projects/{project_id}/fixes", status_code=202)
def request_fixes(
    project_id: int,
    body: FixRequestIn,
    user: User = Depends(current_user),
    uow: UnitOfWork = Depends(get_uow),
):
    project = owned_project(uow, user, project_id)
    fix_service.request_fixes(uow, project, body.finding_ids, body.provider)
    return fix_service.listing(uow, project)


@router.post("/projects/{project_id}/fixes/{suggestion_id}/regenerate", status_code=202)
def regenerate(
    project_id: int,
    suggestion_id: int,
    user: User = Depends(current_user),
    uow: UnitOfWork = Depends(get_uow),
):
    project = owned_project(uow, user, project_id)
    s = fix_service.owned_suggestion(uow, project, suggestion_id)
    return fix_service.suggestion_view(uow, fix_service.regenerate(uow, project, s))


@router.post("/projects/{project_id}/fixes/{suggestion_id}/reject")
def reject(
    project_id: int,
    suggestion_id: int,
    user: User = Depends(current_user),
    uow: UnitOfWork = Depends(get_uow),
):
    project = owned_project(uow, user, project_id)
    s = fix_service.owned_suggestion(uow, project, suggestion_id)
    return fix_service.suggestion_view(uow, fix_service.reject(uow, s))


@router.post("/projects/{project_id}/validations", status_code=202)
def start_validation(
    project_id: int,
    body: ValidateIn,
    user: User = Depends(current_user),
    uow: UnitOfWork = Depends(get_uow),
):
    project = owned_project(uow, user, project_id)
    v = validation_service.start(uow, project, body.fix_ids)
    return validation_service.validation_out(uow, v)


@router.get("/projects/{project_id}/validations/latest")
def latest_validation(
    project_id: int, user: User = Depends(current_user), uow: UnitOfWork = Depends(get_uow)
):
    """MK9.2: the latest validation, the approved fixes ready to deliver and the last delivery."""
    project = owned_project(uow, user, project_id)
    validation_service.active_validation(uow, project.id)  # expire a stuck run
    v = validation_service.latest(uow, project)
    d = delivery_service.latest_delivery(uow, project)
    try:
        ready = delivery_service.summary(uow, project)
    except BusinessError:
        ready = None
    return {
        "validation": validation_service.validation_out(uow, v) if v else None,
        "delivery_summary": ready,
        "last_delivery": delivery_service.delivery_out(uow, d) if d else None,
    }


@router.post("/projects/{project_id}/validations/{validation_id}/approve")
def approve(
    project_id: int,
    validation_id: int,
    body: ApproveIn,
    user: User = Depends(current_user),
    uow: UnitOfWork = Depends(get_uow),
):
    project = owned_project(uow, user, project_id)
    v = validation_service.owned_validation(uow, project, validation_id)
    validation_service.approve(uow, project, v, body.fix_ids)
    return {
        "validation": validation_service.validation_out(uow, v),
        "delivery_summary": delivery_service.summary(uow, project),
    }


@router.get("/projects/{project_id}/branch-exists")
def branch_exists(
    project_id: int,
    name: str,
    user: User = Depends(current_user),
    uow: UnitOfWork = Depends(get_uow),
):
    """E9.14: checked while the user types the new branch name."""
    project = owned_project(uow, user, project_id)
    return {"exists": delivery_service.check_branch(uow, project, name)}


@router.post("/projects/{project_id}/deliveries", status_code=201)
def create_delivery(
    project_id: int,
    body: DeliveryIn,
    user: User = Depends(current_user),
    uow: UnitOfWork = Depends(get_uow),
):
    project = owned_project(uow, user, project_id)
    if body.type == "PULL_REQUEST":
        d = delivery_service.create_pull_request(
            uow, project, body.branch_name or "", body.pr_title or ""
        )
    else:
        d = delivery_service.create_patch(uow, project)
    return delivery_service.delivery_out(uow, d)


@router.get("/projects/{project_id}/deliveries/{delivery_id}/patch")
def download_patch(
    project_id: int,
    delivery_id: int,
    user: User = Depends(current_user),
    uow: UnitOfWork = Depends(get_uow),
):
    project = owned_project(uow, user, project_id)
    d = delivery_service.owned_delivery(uow, project, delivery_id)
    if d.type != "PATCH" or d.patch is None:
        raise BusinessError(ErrorKind.NOT_FOUND, "not_found", "This delivery has no patch.")
    name = delivery_service.patch_file_name(uow, project, d)
    return Response(
        content=d.patch,
        media_type="text/x-diff; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )
