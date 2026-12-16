"""Projects and project settings (FR4, FR5; MK4.1, MK4.2, MK5.1 to MK5.4).

Ownership, defaults, creation from a GitHub or local source, settings validation and the
active-work check that blocks deletion."""

from dataclasses import dataclass
from datetime import datetime
from pathlib import PurePosixPath

from app.business.entities import (
    ArchitectureLayer,
    GitHubConnection,
    LocalRepository,
    Project,
    ProjectConfiguration,
    Scan,
    User,
)
from app.business.exceptions import BusinessError, DuplicateRecord, ErrorKind
from app.business.rules.catalogue import (
    ANALYSER_NAMES,
    ANALYSERS,
    DEFAULT_EXCLUSIONS,
    DEFAULT_THRESHOLDS,
    RULES,
)
from app.business.services.analysis import saved_index
from app.business.services.analysis.analysers.ml import current_threshold
from app.business.services.fixes.validations import active_validation
from app.business.services.repositories import github_connections
from app.business.services.scans import scans as scan_service
from app.business.transactions import UnitOfWork
from app.persistence.filesystem.archives import list_entries
from app.persistence.filesystem.workspace import temporary_directory
from app.persistence.github import client as github
from app.persistence.github.client import GitHubError
from app.persistence.repositories import fixes as fixes_repo
from app.persistence.repositories import local_repositories as local_repos
from app.persistence.repositories import projects as projects_repo
from app.persistence.storage.file_store import get_store

SAVED = "Saved. Applies from the next scan."
NAME_TAKEN_MESSAGE = "You already have a project with this name."


def _name_taken() -> BusinessError:
    return BusinessError(
        ErrorKind.CONFLICT, "name_taken", NAME_TAKEN_MESSAGE, fields={"name": NAME_TAKEN_MESSAGE}
    )


def _invalid(message: str, **fields: str) -> BusinessError:
    return BusinessError(ErrorKind.INVALID, "validation_error", message, fields=fields or None)


# ----------------------------------------------------------------------------- views


@dataclass
class ProjectView:
    """A project with what MK4.1 shows beside it."""

    project: Project
    local: LocalRepository | None
    local_uploaded_at: datetime | None
    has_active_work: bool
    last_scan: Scan | None
    open_findings: dict[str, int]


@dataclass
class SettingsView:
    """MK5.1 to MK5.4: everything on the Project Settings tabs."""

    configuration: ProjectConfiguration
    layers: list[ArchitectureLayer]
    allowed: list[list[str]]


def rule_catalogue() -> dict:
    """FR5.7: rules grouped by analyser with ID, name, description and default severity."""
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


def view(uow: UnitOfWork, project: Project) -> ProjectView:
    local = (
        local_repos.get(uow, project.local_repository_id) if project.local_repository_id else None
    )
    versions = local_repos.versions(uow, local.id) if local else []
    return ProjectView(
        project=project,
        local=local,
        local_uploaded_at=versions[0].uploaded_at if versions else None,
        has_active_work=scan_service.active_scan(uow, project.id) is not None,
        last_scan=scan_service.latest_scan(uow, project.id),
        open_findings=scan_service.open_counts(
            uow, project.id, scan_service.source_context(project)
        ),
    )


def settings_view(uow: UnitOfWork, project: Project) -> SettingsView:
    layers = projects_repo.layers(uow, project.id)
    names = {layer.id: layer.name for layer in layers}
    deps = projects_repo.layer_dependencies(uow, list(names))
    return SettingsView(
        configuration=projects_repo.configuration(uow, project.id),
        layers=layers,
        allowed=sorted([names[d.from_layer_id], names[d.to_layer_id]] for d in deps),
    )


# ----------------------------------------------------------------------------- projects


def owned_project(uow: UnitOfWork, user: User, project_id: int) -> Project:
    """Load a project only if it belongs to the user (SEC-1). Others get a plain 404."""
    project = projects_repo.owned(uow, user.id, project_id)
    if project is None:
        raise BusinessError(ErrorKind.NOT_FOUND, "not_found", "Project not found.")
    return project


def default_configuration() -> ProjectConfiguration:
    """FR4.12 / FR5.21: every analyser and rule on, default thresholds and exclusions.
    Layer checks stay off until a layer is mapped."""
    return ProjectConfiguration(
        enabled_analysers=list(ANALYSERS),
        rule_settings={},
        thresholds=dict(DEFAULT_THRESHOLDS),
        exclusions=list(DEFAULT_EXCLUSIONS),
        pr_comments_enabled=False,
    )


def list_projects(uow: UnitOfWork, user: User) -> list[ProjectView]:
    return [view(uow, p) for p in projects_repo.list_for_user(uow, user.id)]


def _github_connection(uow: UnitOfWork, user: User) -> GitHubConnection:
    conn = github_connections.connection(uow, user)
    if conn is None or conn.status != "CONNECTED":
        raise BusinessError(ErrorKind.CONFLICT, "github_not_connected", "Connect GitHub first.")
    return conn


def _check_branch(
    uow: UnitOfWork,
    conn: GitHubConnection,
    full_name: str,
    branch: str,
    repo_id: int | None = None,
) -> github.Repo:
    try:
        repo = github.ensure_repository(conn.installation_id, full_name, repo_id)
        branches = github.list_branches(conn.installation_id, repo.full_name)
    except GitHubError as exc:
        raise github_connections.failure(uow, conn, exc) from exc  # E3.16
    if branch not in branches:
        raise _invalid("Choose a branch.", branch="This branch doesn't exist.")
    return repo


def create_project(
    uow: UnitOfWork,
    user: User,
    name: str,
    source_type: str,
    github_repo_full_name: str | None,
    branch: str | None,
    local_repository_id: int | None,
) -> ProjectView:
    """FR4.7 to FR4.12."""
    if projects_repo.name_taken(uow, user.id, name):
        raise _name_taken()
    project = Project(user_id=user.id, name=name, source_type=source_type)
    if source_type == "GITHUB":
        conn = _github_connection(uow, user)
        repo = _check_branch(uow, conn, github_repo_full_name or "", branch or "")
        project.github_repo_id = repo.id
        project.github_repo_full_name = repo.full_name
        project.branch = branch
    else:
        local = local_repos.get(uow, local_repository_id) if local_repository_id else None
        if local is None or local.user_id != user.id:
            raise BusinessError(ErrorKind.NOT_FOUND, "not_found", "Local repository not found.")
        if projects_repo.linked_to_local_repository(uow, local.id):
            raise BusinessError(
                ErrorKind.CONFLICT,
                "repository_linked",
                "This local repository is already linked to a project.",
                fields={"local_repository_id": "Already linked to another project."},
            )
        project.local_repository_id = local.id
    try:
        projects_repo.add(uow, project, default_configuration())
        uow.commit()
    except DuplicateRecord as exc:
        raise _name_taken() from exc
    return view(uow, project)


def update_project(
    uow: UnitOfWork, user: User, project_id: int, name: str, branch: str | None
) -> ProjectView:
    """FR4.5: rename, and for GitHub projects change the branch. The source is fixed."""
    project = owned_project(uow, user, project_id)
    if projects_repo.name_taken(uow, user.id, name, exclude_id=project.id):
        raise _name_taken()
    project.name = name
    if project.source_type == "GITHUB" and branch and branch != project.branch:
        conn = _github_connection(uow, user)
        _check_branch(
            uow, conn, project.github_repo_full_name or "", branch, project.github_repo_id
        )
        project.branch = branch
    projects_repo.save(uow, project)
    uow.commit()
    return view(uow, project)


def project_has_active_work(uow: UnitOfWork, project: Project) -> bool:
    """FR4.6: a running scan, fix generation, validation or PR creation blocks deletion.

    PR creation runs inside its request, so it cannot be left running.
    """
    if scan_service.active_scan(uow, project.id) is not None:
        return True
    if active_validation(uow, project.id) is not None:
        return True
    return fixes_repo.any_generating(uow, [project.id])


def delete_project(uow: UnitOfWork, user: User, project_id: int) -> None:
    """FR4.6 / E4.10."""
    project = owned_project(uow, user, project_id)
    if project_has_active_work(uow, project):
        raise BusinessError(
            ErrorKind.CONFLICT,
            "work_running",
            "Wait for the running scan, fix generation or validation to finish.",
        )
    saved_index.delete(uow, project)
    projects_repo.delete_project(uow, project)
    uow.commit()


def local_folders(uow: UnitOfWork, repo: LocalRepository) -> list[str]:
    """Directory paths inside the latest uploaded archive, without extracting it."""
    if not repo.archive_path:
        return []
    with temporary_directory("codeaudit-tree-") as tmp:
        path = tmp / "archive.zip"
        get_store(uow).get_to(repo.archive_path, path)
        names = list_entries(path)
    dirs: set[str] = set()
    for name in names:
        parts = PurePosixPath(name.replace("\\", "/")).parts
        # Every parent directory of every entry; a trailing "/" entry is itself a directory.
        upto = len(parts) if name.endswith("/") else len(parts) - 1
        for i in range(1, upto + 1):
            dirs.add("/".join(parts[:i]))
    return sorted(d for d in dirs if d and ".." not in d.split("/"))


def folders(uow: UnitOfWork, user: User, project_id: int) -> list[str]:
    """FR5.3: folder structure for the layer path picker."""
    project = owned_project(uow, user, project_id)
    if project.source_type == "LOCAL":
        local = local_repos.get(uow, project.local_repository_id)
        return local_folders(uow, local) if local else []
    conn = _github_connection(uow, user)
    try:
        repo = github.ensure_repository(
            conn.installation_id, project.github_repo_full_name or "", project.github_repo_id
        )
        return github.list_directories(conn.installation_id, repo.full_name, project.branch or "")
    except GitHubError as exc:
        raise github_connections.failure(uow, conn, exc) from exc


# ----------------------------------------------------------------------------- settings


@dataclass
class LayerInput:
    name: str
    description: str | None
    paths: list[str]


def _saved(uow: UnitOfWork, project: Project) -> SettingsView:
    uow.commit()
    return settings_view(uow, project)


def save_architecture(
    uow: UnitOfWork,
    user: User,
    project_id: int,
    layers: list[LayerInput],
    allowed: list[tuple[str, str]],
) -> SettingsView:
    """FR5.1 to FR5.6: layers, their paths and the allowed import directions."""
    project = owned_project(uow, user, project_id)
    names = [layer.name for layer in layers]
    lowered = [n.lower() for n in names]
    dup = next((n for i, n in enumerate(names) if lowered.index(n.lower()) != i), None)
    if dup:
        raise _invalid("Layer name already exists.", layers=f"Layer name already exists: {dup}")
    owner: dict[str, str] = {}
    for layer in layers:
        if not layer.paths:
            raise _invalid(
                "Map at least one path to each layer.",
                layers=f"Map at least one path to {layer.name}.",
            )
        for path in layer.paths:
            if path in owner and owner[path] != layer.name:
                message = f"{path} already belongs to {owner[path]}."
                raise _invalid(message, layers=message)
            owner[path] = layer.name
    for src, dst in allowed:
        if src not in names or dst not in names or src == dst:
            raise _invalid("Dependency rules must name two different layers.")
    projects_repo.replace_architecture(
        uow,
        project.id,
        [
            ArchitectureLayer(
                name=layer.name,
                description=(layer.description or "").strip() or None,
                paths=sorted(set(layer.paths)),
            )
            for layer in layers
        ],
        {(src, dst) for src, dst in allowed},
    )
    return _saved(uow, project)


def save_rules(
    uow: UnitOfWork,
    user: User,
    project_id: int,
    enabled_analysers: list[str],
    rule_settings: dict[str, dict],
) -> SettingsView:
    """FR5.9 to FR5.12. Only non-default settings are stored."""
    project = owned_project(uow, user, project_id)
    config = projects_repo.configuration(uow, project.id)
    config.enabled_analysers = enabled_analysers
    config.rule_settings = {
        rule_id: s
        for rule_id, s in rule_settings.items()
        if s.get("enabled") is False or s.get("severity_override")
    }
    projects_repo.save_configuration(uow, config)
    return _saved(uow, project)


def save_thresholds(uow: UnitOfWork, user: User, project_id: int, thresholds: dict) -> SettingsView:
    """FR5.13 to FR5.18."""
    project = owned_project(uow, user, project_id)
    config = projects_repo.configuration(uow, project.id)
    config.thresholds = thresholds
    projects_repo.save_configuration(uow, config)
    return _saved(uow, project)


def save_exclusions(
    uow: UnitOfWork, user: User, project_id: int, exclusions: list[str], pr_comments_enabled: bool
) -> SettingsView:
    """FR5.19 to FR5.22. PR comments are for GitHub projects only (E5.10)."""
    project = owned_project(uow, user, project_id)
    if pr_comments_enabled and project.source_type != "GITHUB":
        raise _invalid("Available for GitHub projects only.")
    config = projects_repo.configuration(uow, project.id)
    config.exclusions = exclusions
    config.pr_comments_enabled = pr_comments_enabled
    projects_repo.save_configuration(uow, config)
    return _saved(uow, project)
