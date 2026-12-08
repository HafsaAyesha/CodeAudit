"""Projects and project settings (MK4.1, MK4.2, MK5.1 to MK5.4)."""

from fastapi import APIRouter, Depends
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.business.exceptions import BusinessError, ErrorKind
from app.business.rules.catalogue import (
    ANALYSER_NAMES,
    ANALYSERS,
    DEFAULT_EXCLUSIONS,
    DEFAULT_THRESHOLDS,
    RULES,
)
from app.business.services.analysis.analysers.ml import current_threshold
from app.business.services.projects.projects import (
    default_configuration,
    local_folders,
    owned_project,
    project_has_active_work,
)
from app.business.services.repositories import github_connections
from app.business.services.scans import scans as scan_service
from app.persistence.database.models import (
    ArchitectureLayer,
    GitHubConnection,
    LayerDependency,
    LocalRepository,
    Project,
    User,
)
from app.persistence.database.session import get_db
from app.persistence.github import client as github
from app.persistence.github.client import GitHubError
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

router = APIRouter(tags=["projects"])

SAVED = "Saved. Applies from the next scan."


# ----------------------------------------------------------------------------- catalogue


@router.get("/analysis/rules", dependencies=[Depends(current_user)])
def rule_catalogue() -> dict:
    """FR5.7: rules grouped by analyser with ID, name, description and default severity.

    Only the Project Settings screen uses it, so it needs a session like every screen (FR2.4).
    """
    return {
        "analysers": [
            {
                "id": a,
                "name": ANALYSER_NAMES[a],
                "rules": [r.as_dict() for r in RULES if r.analyser == a],
            }
            for a in ANALYSERS
        ],
        "ml_confidence_threshold": current_threshold(),
        "default_thresholds": DEFAULT_THRESHOLDS,
        "default_exclusions": DEFAULT_EXCLUSIONS,
    }


# ----------------------------------------------------------------------------- projects


def _name_taken(db: Session, user: User, name: str, exclude_id: int | None = None) -> bool:
    stmt = select(Project.id).where(Project.user_id == user.id, Project.name == name)
    if exclude_id is not None:
        stmt = stmt.where(Project.id != exclude_id)
    return db.scalar(stmt) is not None


NAME_TAKEN = BusinessError(
    ErrorKind.CONFLICT,
    "name_taken",
    "You already have a project with this name.",
    fields={"name": "You already have a project with this name."},
)


def project_out(db: Session, project: Project) -> ProjectOut:
    local = (
        db.get(LocalRepository, project.local_repository_id)
        if project.local_repository_id
        else None
    )
    return ProjectOut(
        id=project.id,
        name=project.name,
        source_type=project.source_type,
        github_repo_full_name=project.github_repo_full_name,
        branch=project.branch,
        local_repository_id=project.local_repository_id,
        local_repository_name=local.name if local else None,
        local_version=local.latest_version if local else None,
        local_uploaded_at=local.versions[0].uploaded_at if local and local.versions else None,
        created_at=project.created_at,
        updated_at=project.updated_at,
        has_active_work=scan_service.active_scan(db, project.id) is not None,
        last_scan=_last_scan(db, project),
        open_findings=scan_service.open_counts(
            db, project.id, scan_service.source_context(project)
        ),
    )


def _last_scan(db: Session, project: Project) -> dict | None:
    scan = scan_service.latest_scan(db, project.id)
    if scan is None:
        return None
    return {
        "scan_number": scan.scan_number,
        "status": scan.status,
        "finished_at": scan.finished_at,
        "queued_at": scan.queued_at,
    }


def _github_connection(db: Session, user: User) -> GitHubConnection:
    conn = github_connections.connection(db, user)
    if conn is None or conn.status != "CONNECTED":
        raise BusinessError(ErrorKind.CONFLICT, "github_not_connected", "Connect GitHub first.")
    return conn


def _github_failure(db: Session, conn: GitHubConnection, exc: GitHubError) -> BusinessError:
    return github_connections.failure(db, conn, exc)  # E3.16


@router.get("/projects", response_model=list[ProjectOut])
def list_projects(user: User = Depends(current_user), db: Session = Depends(get_db)):
    projects = db.scalars(
        select(Project).where(Project.user_id == user.id).order_by(Project.updated_at.desc())
    ).all()
    return [project_out(db, p) for p in projects]


@router.post("/projects", status_code=201, response_model=ProjectOut)
def create_project(
    body: ProjectCreateIn, user: User = Depends(current_user), db: Session = Depends(get_db)
):
    """FR4.7 to FR4.12."""
    if _name_taken(db, user, body.name):
        raise NAME_TAKEN
    project = Project(user_id=user.id, name=body.name, source_type=body.source_type)
    if body.source_type == "GITHUB":
        conn = _github_connection(db, user)
        try:
            repo = github.ensure_repository(conn.installation_id, body.github_repo_full_name or "")
            branches = github.list_branches(conn.installation_id, repo.full_name)
        except GitHubError as exc:
            raise _github_failure(db, conn, exc) from exc
        if body.branch not in branches:
            raise BusinessError(
                ErrorKind.INVALID,
                "validation_error",
                "Choose a branch.",
                fields={"branch": "This branch doesn't exist."},
            )
        project.github_repo_id = repo.id
        project.github_repo_full_name = repo.full_name
        project.branch = body.branch
    else:
        local = db.get(LocalRepository, body.local_repository_id)
        if local is None or local.user_id != user.id:
            raise BusinessError(ErrorKind.NOT_FOUND, "not_found", "Local repository not found.")
        if db.scalar(select(Project.id).where(Project.local_repository_id == local.id)):
            raise BusinessError(
                ErrorKind.CONFLICT,
                "repository_linked",
                "This local repository is already linked to a project.",
                fields={"local_repository_id": "Already linked to another project."},
            )
        project.local_repository_id = local.id
    project.configuration = default_configuration()
    db.add(project)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise NAME_TAKEN from exc
    return project_out(db, project)


@router.get("/projects/{project_id}", response_model=ProjectOut)
def get_project(project_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return project_out(db, owned_project(db, user, project_id))


@router.put("/projects/{project_id}", response_model=ProjectOut)
def update_project(
    project_id: int,
    body: ProjectUpdateIn,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    """FR4.5: rename, and for GitHub projects change the branch. The source is fixed."""
    project = owned_project(db, user, project_id)
    if _name_taken(db, user, body.name, exclude_id=project.id):
        raise NAME_TAKEN
    project.name = body.name
    if project.source_type == "GITHUB" and body.branch and body.branch != project.branch:
        conn = _github_connection(db, user)
        try:
            repo = github.ensure_repository(
                conn.installation_id, project.github_repo_full_name or "", project.github_repo_id
            )
            branches = github.list_branches(conn.installation_id, repo.full_name)
        except GitHubError as exc:
            raise _github_failure(db, conn, exc) from exc
        if body.branch not in branches:
            raise BusinessError(
                ErrorKind.INVALID,
                "validation_error",
                "Choose a branch.",
                fields={"branch": "This branch doesn't exist."},
            )
        project.branch = body.branch
    db.commit()
    return project_out(db, project)


@router.delete("/projects/{project_id}", status_code=204)
def delete_project(
    project_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)
) -> None:
    """FR4.6 / E4.10."""
    project = owned_project(db, user, project_id)
    if project_has_active_work(db, project):
        raise BusinessError(
            ErrorKind.CONFLICT,
            "work_running",
            "Wait for the running scan, fix generation or validation to finish.",
        )
    db.delete(project)
    db.commit()


@router.get("/projects/{project_id}/folders")
def folders(project_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """FR5.3: folder structure for the layer path picker."""
    project = owned_project(db, user, project_id)
    if project.source_type == "LOCAL":
        local = db.get(LocalRepository, project.local_repository_id)
        return {"folders": local_folders(db, local) if local else []}
    conn = _github_connection(db, user)
    try:
        repo = github.ensure_repository(
            conn.installation_id, project.github_repo_full_name or "", project.github_repo_id
        )
        return {
            "folders": github.list_directories(
                conn.installation_id, repo.full_name, project.branch or ""
            )
        }
    except GitHubError as exc:
        raise _github_failure(db, conn, exc) from exc


# ----------------------------------------------------------------------------- settings


def settings_out(db: Session, project: Project) -> SettingsOut:
    config = project.configuration
    layer_ids = {layer.id: layer.name for layer in project.layers}
    deps = (
        db.scalars(
            select(LayerDependency).where(LayerDependency.from_layer_id.in_(layer_ids.keys()))
        ).all()
        if layer_ids
        else []
    )
    return SettingsOut(
        architecture={
            "layers": [
                {
                    "id": layer.id,
                    "name": layer.name,
                    "description": layer.description,
                    "paths": layer.paths,
                }
                for layer in project.layers
            ],
            "allowed": sorted([layer_ids[d.from_layer_id], layer_ids[d.to_layer_id]] for d in deps),
        },
        enabled_analysers=config.enabled_analysers,
        rule_settings=config.rule_settings,
        thresholds=config.thresholds,
        exclusions=config.exclusions,
        pr_comments_enabled=config.pr_comments_enabled,
        updated_at=config.updated_at,
    )


@router.get("/projects/{project_id}/settings", response_model=SettingsOut)
def get_settings_(
    project_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)
):
    return settings_out(db, owned_project(db, user, project_id))


def _saved(db: Session, project: Project) -> dict:
    db.commit()
    db.refresh(project)
    return {"message": SAVED, "settings": settings_out(db, project)}


@router.put("/projects/{project_id}/settings/architecture")
def save_architecture(
    project_id: int,
    body: ArchitectureIn,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    """FR5.1 to FR5.6: layers, their paths and the allowed import directions."""
    project = owned_project(db, user, project_id)
    names = [layer.name for layer in body.layers]
    lowered = [n.lower() for n in names]
    dup = next((n for i, n in enumerate(names) if lowered.index(n.lower()) != i), None)
    if dup:
        raise BusinessError(
            ErrorKind.INVALID,
            "validation_error",
            "Layer name already exists.",
            fields={"layers": f"Layer name already exists: {dup}"},
        )
    owner: dict[str, str] = {}
    for layer in body.layers:
        if not layer.paths:
            raise BusinessError(
                ErrorKind.INVALID,
                "validation_error",
                "Map at least one path to each layer.",
                fields={"layers": f"Map at least one path to {layer.name}."},
            )
        for path in layer.paths:
            if path in owner and owner[path] != layer.name:
                raise BusinessError(
                    ErrorKind.INVALID,
                    "validation_error",
                    f"{path} already belongs to {owner[path]}.",
                    fields={"layers": f"{path} already belongs to {owner[path]}."},
                )
            owner[path] = layer.name
    for src, dst in body.allowed:
        if src not in names or dst not in names or src == dst:
            raise BusinessError(
                ErrorKind.INVALID,
                "validation_error",
                "Dependency rules must name two different layers.",
            )

    # Replace the architecture as a whole; ids of layers are not stable across saves.
    db.execute(delete(ArchitectureLayer).where(ArchitectureLayer.project_id == project.id))
    db.flush()
    created: dict[str, ArchitectureLayer] = {}
    for layer in body.layers:
        row = ArchitectureLayer(
            project_id=project.id,
            name=layer.name,
            description=(layer.description or "").strip() or None,
            paths=sorted(set(layer.paths)),
        )
        db.add(row)
        created[layer.name] = row
    db.flush()
    for src, dst in set(body.allowed):
        db.add(LayerDependency(from_layer_id=created[src].id, to_layer_id=created[dst].id))
    db.expire(project, ["layers"])
    return _saved(db, project)


@router.put("/projects/{project_id}/settings/rules")
def save_rules(
    project_id: int,
    body: RulesIn,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    """FR5.9 to FR5.12. Only non-default settings are stored."""
    project = owned_project(db, user, project_id)
    config = project.configuration
    config.enabled_analysers = body.enabled_analysers
    config.rule_settings = {
        rule_id: s.model_dump(exclude_defaults=True)
        for rule_id, s in body.rule_settings.items()
        if not s.enabled or s.severity_override
    }
    return _saved(db, project)


@router.put("/projects/{project_id}/settings/thresholds")
def save_thresholds(
    project_id: int,
    body: ThresholdsIn,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    """FR5.13 to FR5.18."""
    project = owned_project(db, user, project_id)
    project.configuration.thresholds = body.model_dump()
    return _saved(db, project)


@router.put("/projects/{project_id}/settings/exclusions")
def save_exclusions(
    project_id: int,
    body: ExclusionsIn,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    """FR5.19 to FR5.22. PR comments are for GitHub projects only (E5.10)."""
    project = owned_project(db, user, project_id)
    if body.pr_comments_enabled and project.source_type != "GITHUB":
        raise BusinessError(
            ErrorKind.INVALID, "validation_error", "Available for GitHub projects only."
        )
    project.configuration.exclusions = body.exclusions
    project.configuration.pr_comments_enabled = body.pr_comments_enabled
    return _saved(db, project)
