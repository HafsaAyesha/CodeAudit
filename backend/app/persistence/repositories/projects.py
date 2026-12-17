"""Data access for projects, their configuration and architecture layers (SDS 3.5.7 to 3.5.10)."""

from sqlalchemy import delete, select

from app.business.entities import (
    ArchitectureLayer,
    LayerDependency,
    Project,
    ProjectConfiguration,
)
from app.persistence.database import models as M
from app.persistence.database.unit_of_work import UnitOfWork, orm
from app.persistence.mappings import maybe, to_entities
from app.persistence.repositories import base


def get(uow: UnitOfWork, project_id: int) -> Project | None:
    return base.get(uow, Project, project_id)


def get_for_update(uow: UnitOfWork, project_id: int) -> Project | None:
    """The project row, locked until the transaction ends and read fresh from the database."""
    return base.get_for_update(uow, Project, project_id)


def owned(uow: UnitOfWork, user_id: int, project_id: int) -> Project | None:
    return maybe(
        orm(uow).scalar(
            select(M.Project).where(M.Project.id == project_id, M.Project.user_id == user_id)
        )
    )


def lock(uow: UnitOfWork, project_id: int) -> None:
    """Serialise work that must not overlap per project (one active scan, one validation)."""
    orm(uow).execute(select(M.Project.id).where(M.Project.id == project_id).with_for_update())


def list_for_user(uow: UnitOfWork, user_id: int) -> list[Project]:
    return to_entities(
        orm(uow).scalars(
            select(M.Project)
            .where(M.Project.user_id == user_id)
            .order_by(M.Project.updated_at.desc())
        )
    )


def ids_for_user(uow: UnitOfWork, user_id: int) -> list[int]:
    return list(orm(uow).scalars(select(M.Project.id).where(M.Project.user_id == user_id)).all())


def name_taken(uow: UnitOfWork, user_id: int, name: str, exclude_id: int | None = None) -> bool:
    stmt = select(M.Project.id).where(M.Project.user_id == user_id, M.Project.name == name)
    if exclude_id is not None:
        stmt = stmt.where(M.Project.id != exclude_id)
    return orm(uow).scalar(stmt) is not None


def linked_to_local_repository(uow: UnitOfWork, local_repository_id: int) -> bool:
    return (
        orm(uow).scalar(
            select(M.Project.id).where(M.Project.local_repository_id == local_repository_id)
        )
        is not None
    )


def ids_for_local_repository(uow: UnitOfWork, local_repository_id: int) -> list[int]:
    return list(
        orm(uow).scalars(
            select(M.Project.id).where(M.Project.local_repository_id == local_repository_id)
        )
    )


def add(uow: UnitOfWork, project: Project, configuration: ProjectConfiguration) -> Project:
    base.add(uow, project)
    configuration.project_id = project.id
    base.add(uow, configuration)
    return project


def save(uow: UnitOfWork, project: Project) -> Project:
    return base.save_and_refresh(uow, project)


def delete_project(uow: UnitOfWork, project: Project) -> None:
    base.delete(uow, project)


def configuration(uow: UnitOfWork, project_id: int) -> ProjectConfiguration:
    config = base.get(uow, ProjectConfiguration, project_id)
    assert config is not None, "every project has a configuration (FR4.12)"
    return config


def save_configuration(uow: UnitOfWork, config: ProjectConfiguration) -> ProjectConfiguration:
    return base.save_and_refresh(uow, config)


def layers(uow: UnitOfWork, project_id: int) -> list[ArchitectureLayer]:
    return to_entities(
        orm(uow).scalars(
            select(M.ArchitectureLayer)
            .where(M.ArchitectureLayer.project_id == project_id)
            .order_by(M.ArchitectureLayer.id)
        )
    )


def has_layers(uow: UnitOfWork, project_id: int) -> bool:
    return (
        orm(uow).scalar(
            select(M.ArchitectureLayer.id).where(M.ArchitectureLayer.project_id == project_id)
        )
        is not None
    )


def layer_dependencies(uow: UnitOfWork, layer_ids: list[int]) -> list[LayerDependency]:
    if not layer_ids:
        return []
    return to_entities(
        orm(uow).scalars(
            select(M.LayerDependency).where(M.LayerDependency.from_layer_id.in_(layer_ids))
        )
    )


def replace_architecture(
    uow: UnitOfWork,
    project_id: int,
    new_layers: list[ArchitectureLayer],
    allowed: set[tuple[str, str]],
) -> None:
    """Replace layers and allowed directions as a whole; layer ids aren't stable across saves."""
    session = orm(uow)
    session.execute(delete(M.ArchitectureLayer).where(M.ArchitectureLayer.project_id == project_id))
    session.flush()
    created: dict[str, ArchitectureLayer] = {}
    for layer in new_layers:
        layer.project_id = project_id
        created[layer.name] = base.add(uow, layer)
    for src, dst in allowed:
        base.add(uow, LayerDependency(from_layer_id=created[src].id, to_layer_id=created[dst].id))


def github_projects_by_repo(uow: UnitOfWork, user_id: int) -> dict[int, str]:
    """FR3.12 / MK3.2 "In project": the user's project for each GitHub repository id."""
    rows = (
        orm(uow)
        .execute(
            select(M.Project.github_repo_id, M.Project.name)
            .where(M.Project.user_id == user_id, M.Project.github_repo_id.is_not(None))
            .order_by(M.Project.created_at)
        )
        .all()
    )
    projects: dict[int, str] = {}
    for repo_id, name in rows:
        projects.setdefault(repo_id, name)  # the earliest, if several
    return projects
