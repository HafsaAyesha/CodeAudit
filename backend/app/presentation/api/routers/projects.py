"""Projects and project settings (MK4.1, MK4.2, MK5.1 to MK5.4).

HTTP only: the rules are in business.services.projects.projects."""

from fastapi import APIRouter, Depends

from app.business.entities import User
from app.business.services.projects import projects as service
from app.business.services.projects.projects import LayerInput
from app.business.transactions import UnitOfWork
from app.presentation.api.schemas.projects import (
    ArchitectureIn,
    ExclusionsIn,
    ProjectCreateIn,
    ProjectOut,
    ProjectUpdateIn,
    RulesIn,
    SettingsOut,
    ThresholdsIn,
)
from app.presentation.dependencies.auth import current_user
from app.presentation.dependencies.database import get_uow

router = APIRouter(tags=["projects"])


def _saved(view: service.SettingsView) -> dict:
    return {"message": service.SAVED, "settings": SettingsOut.from_view(view)}


@router.get("/analysis/rules", dependencies=[Depends(current_user)])
def rule_catalogue() -> dict:
    """FR5.7: rules grouped by analyser with ID, name, description and default severity.

    Only the Project Settings screen uses it, so it needs a session like every screen (FR2.4).
    """
    return service.rule_catalogue()


@router.get("/projects", response_model=list[ProjectOut])
def list_projects(user: User = Depends(current_user), uow: UnitOfWork = Depends(get_uow)):
    return [ProjectOut.from_view(v) for v in service.list_projects(uow, user)]


@router.post("/projects", status_code=201, response_model=ProjectOut)
def create_project(
    body: ProjectCreateIn, user: User = Depends(current_user), uow: UnitOfWork = Depends(get_uow)
):
    """FR4.7 to FR4.12."""
    view = service.create_project(
        uow,
        user,
        body.name,
        body.source_type,
        body.github_repo_full_name,
        body.branch,
        body.local_repository_id,
    )
    return ProjectOut.from_view(view)


@router.get("/projects/{project_id}", response_model=ProjectOut)
def get_project(
    project_id: int, user: User = Depends(current_user), uow: UnitOfWork = Depends(get_uow)
):
    return ProjectOut.from_view(service.view(uow, service.owned_project(uow, user, project_id)))


@router.put("/projects/{project_id}", response_model=ProjectOut)
def update_project(
    project_id: int,
    body: ProjectUpdateIn,
    user: User = Depends(current_user),
    uow: UnitOfWork = Depends(get_uow),
):
    """FR4.5: rename, and for GitHub projects change the branch. The source is fixed."""
    return ProjectOut.from_view(
        service.update_project(uow, user, project_id, body.name, body.branch)
    )


@router.delete("/projects/{project_id}", status_code=204)
def delete_project(
    project_id: int, user: User = Depends(current_user), uow: UnitOfWork = Depends(get_uow)
) -> None:
    """FR4.6 / E4.10."""
    service.delete_project(uow, user, project_id)


@router.get("/projects/{project_id}/folders")
def folders(
    project_id: int, user: User = Depends(current_user), uow: UnitOfWork = Depends(get_uow)
):
    """FR5.3: folder structure for the layer path picker."""
    return {"folders": service.folders(uow, user, project_id)}


@router.get("/projects/{project_id}/settings", response_model=SettingsOut)
def get_settings_(
    project_id: int, user: User = Depends(current_user), uow: UnitOfWork = Depends(get_uow)
):
    project = service.owned_project(uow, user, project_id)
    return SettingsOut.from_view(service.settings_view(uow, project))


@router.put("/projects/{project_id}/settings/architecture")
def save_architecture(
    project_id: int,
    body: ArchitectureIn,
    user: User = Depends(current_user),
    uow: UnitOfWork = Depends(get_uow),
):
    """FR5.1 to FR5.6: layers, their paths and the allowed import directions."""
    layers = [LayerInput(layer.name, layer.description, layer.paths) for layer in body.layers]
    return _saved(service.save_architecture(uow, user, project_id, layers, body.allowed))


@router.put("/projects/{project_id}/settings/rules")
def save_rules(
    project_id: int,
    body: RulesIn,
    user: User = Depends(current_user),
    uow: UnitOfWork = Depends(get_uow),
):
    """FR5.9 to FR5.12. Only non-default settings are stored."""
    settings = {k: s.model_dump(exclude_defaults=True) for k, s in body.rule_settings.items()}
    return _saved(service.save_rules(uow, user, project_id, body.enabled_analysers, settings))


@router.put("/projects/{project_id}/settings/thresholds")
def save_thresholds(
    project_id: int,
    body: ThresholdsIn,
    user: User = Depends(current_user),
    uow: UnitOfWork = Depends(get_uow),
):
    """FR5.13 to FR5.18."""
    return _saved(service.save_thresholds(uow, user, project_id, body.model_dump()))


@router.put("/projects/{project_id}/settings/exclusions")
def save_exclusions(
    project_id: int,
    body: ExclusionsIn,
    user: User = Depends(current_user),
    uow: UnitOfWork = Depends(get_uow),
):
    """FR5.19 to FR5.22. PR comments are for GitHub projects only (E5.10)."""
    return _saved(
        service.save_exclusions(uow, user, project_id, body.exclusions, body.pr_comments_enabled)
    )
