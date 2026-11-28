"""AI Providers settings (MK3.4) and AI fixes (MK9.1)."""

from uuid import UUID

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.deps import current_user
from app.core.db import get_db
from app.models import Finding, User
from app.services import fixes as fix_service
from app.services import provider_keys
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
