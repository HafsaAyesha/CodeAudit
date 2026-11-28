"""AI Providers settings (MK3.4) and AI fixes (MK9.1)."""

from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.deps import current_user
from app.core.db import get_db
from app.core.errors import ApiError
from app.models import Finding, User
from app.services import deliveries as delivery_service
from app.services import fixes as fix_service
from app.services import provider_keys
from app.services import validations as validation_service
from app.services.projects import owned_project

router = APIRouter(tags=["ai"])


class ApiKeyIn(BaseModel):
    api_key: str = Field(min_length=1, max_length=500)


class DefaultIn(BaseModel):
    provider: str


class FixRequestIn(BaseModel):
    finding_ids: list[UUID]
    provider: str | None = None


@router.get("/me/llm-providers")
def list_providers(user: User = Depends(current_user), db: Session = Depends(get_db)):
    return provider_keys.overview(db, user)


@router.put("/me/llm-providers/default")
def set_default(body: DefaultIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    provider_keys.set_default(db, user, body.provider)
    return provider_keys.overview(db, user)


@router.put("/me/llm-providers/{provider}")
def save_key(
    provider: str,
    body: ApiKeyIn,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    provider_keys.save_key(db, user, provider, body.api_key)
    return provider_keys.overview(db, user)


@router.delete("/me/llm-providers/{provider}")
def remove_key(provider: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    provider_keys.remove_key(db, user, provider)
    return provider_keys.overview(db, user)


@router.get("/projects/{project_id}/fixes")
def list_fixes(project_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    project = owned_project(db, user, project_id)
    return fix_service.listing(db, project)


@router.post("/projects/{project_id}/fixes", status_code=202)
def request_fixes(
    project_id: int,
    body: FixRequestIn,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    project = owned_project(db, user, project_id)
    fix_service.request_fixes(db, project, body.finding_ids, body.provider)
    return fix_service.listing(db, project)


def _one(db: Session, s) -> dict:
    finding = db.get(Finding, s.finding_id)
    return fix_service.suggestion_out(s, finding)


@router.post("/projects/{project_id}/fixes/{suggestion_id}/regenerate", status_code=202)
def regenerate(
    project_id: int,
    suggestion_id: int,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    project = owned_project(db, user, project_id)
    s = fix_service.owned_suggestion(db, project, suggestion_id)
    return _one(db, fix_service.regenerate(db, project, s))


@router.post("/projects/{project_id}/fixes/{suggestion_id}/reject")
def reject(
    project_id: int,
    suggestion_id: int,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    project = owned_project(db, user, project_id)
    s = fix_service.owned_suggestion(db, project, suggestion_id)
    return _one(db, fix_service.reject(db, s))


# ---------------------------------------------------------------- validation and delivery (MK9.2)


class ValidateIn(BaseModel):
    fix_ids: list[int]


class ApproveIn(BaseModel):
    fix_ids: list[int]


class DeliveryIn(BaseModel):
    type: Literal["PULL_REQUEST", "PATCH"]
    branch_name: str | None = Field(default=None, max_length=200)
    pr_title: str | None = Field(default=None, max_length=255)


@router.post("/projects/{project_id}/validations", status_code=202)
def start_validation(
    project_id: int,
    body: ValidateIn,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    project = owned_project(db, user, project_id)
    v = validation_service.start(db, project, body.fix_ids)
    db.refresh(v)
    return validation_service.validation_out(db, v)


@router.get("/projects/{project_id}/validations/latest")
def latest_validation(
    project_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)
):
    """MK9.2: the latest validation, the approved fixes ready to deliver and the last delivery."""
    project = owned_project(db, user, project_id)
    validation_service.active_validation(db, project.id)  # expire a stuck run
    v = validation_service.latest(db, project)
    d = delivery_service.latest_delivery(db, project)
    try:
        ready = delivery_service.summary(db, project)
    except ApiError:
        ready = None
    return {
        "validation": validation_service.validation_out(db, v) if v else None,
        "delivery_summary": ready,
        "last_delivery": delivery_service.delivery_out(db, d) if d else None,
    }


@router.post("/projects/{project_id}/validations/{validation_id}/approve")
def approve(
    project_id: int,
    validation_id: int,
    body: ApproveIn,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    project = owned_project(db, user, project_id)
    v = validation_service.owned_validation(db, project, validation_id)
    validation_service.approve(db, project, v, body.fix_ids)
    return {
        "validation": validation_service.validation_out(db, v),
        "delivery_summary": delivery_service.summary(db, project),
    }


@router.get("/projects/{project_id}/branch-exists")
def branch_exists(
    project_id: int,
    name: str,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    """E9.14: checked while the user types the new branch name."""
    project = owned_project(db, user, project_id)
    return {"exists": delivery_service.check_branch(db, project, name)}


@router.post("/projects/{project_id}/deliveries", status_code=201)
def create_delivery(
    project_id: int,
    body: DeliveryIn,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    project = owned_project(db, user, project_id)
    if body.type == "PULL_REQUEST":
        d = delivery_service.create_pull_request(
            db, project, body.branch_name or "", body.pr_title or ""
        )
    else:
        d = delivery_service.create_patch(db, project)
    return delivery_service.delivery_out(db, d)


@router.get("/projects/{project_id}/deliveries/{delivery_id}/patch")
def download_patch(
    project_id: int,
    delivery_id: int,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    project = owned_project(db, user, project_id)
    d = delivery_service.owned_delivery(db, project, delivery_id)
    if d.type != "PATCH" or d.patch is None:
        raise ApiError(404, "not_found", "This delivery has no patch.")
    name = delivery_service.patch_file_name(db, project, d)
    return Response(
        content=d.patch,
        media_type="text/x-diff; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )
