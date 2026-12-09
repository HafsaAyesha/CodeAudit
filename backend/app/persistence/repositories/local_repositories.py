"""Data access for local repositories and their versions (SDS 3.5.5, 3.5.6)."""

from sqlalchemy import select

from app.business.entities import LocalRepository, RepositoryVersion
from app.persistence.database import models as M
from app.persistence.database.unit_of_work import UnitOfWork, orm
from app.persistence.mappings import maybe, to_entities
from app.persistence.repositories import base


def owned(uow: UnitOfWork, user_id: int, repo_id: int) -> LocalRepository | None:
    """The repository, only if it belongs to the user (SEC-1)."""
    return maybe(
        orm(uow).scalar(
            select(M.LocalRepository).where(
                M.LocalRepository.id == repo_id, M.LocalRepository.user_id == user_id
            )
        )
    )


def get(uow: UnitOfWork, repo_id: int) -> LocalRepository | None:
    return base.get(uow, LocalRepository, repo_id)


def list_for_user(uow: UnitOfWork, user_id: int) -> list[LocalRepository]:
    return to_entities(
        orm(uow).scalars(
            select(M.LocalRepository)
            .where(M.LocalRepository.user_id == user_id)
            .order_by(M.LocalRepository.created_at.desc())
        )
    )


def versions(uow: UnitOfWork, repo_id: int) -> list[RepositoryVersion]:
    """Newest first, as MK3.3 lists them."""
    return to_entities(
        orm(uow).scalars(
            select(M.RepositoryVersion)
            .where(M.RepositoryVersion.local_repository_id == repo_id)
            .order_by(M.RepositoryVersion.version_number.desc())
        )
    )


def name_taken(uow: UnitOfWork, user_id: int, name: str) -> bool:
    return (
        orm(uow).scalar(
            select(M.LocalRepository.id).where(
                M.LocalRepository.user_id == user_id, M.LocalRepository.name == name
            )
        )
        is not None
    )


def add(uow: UnitOfWork, repo: LocalRepository) -> LocalRepository:
    """Adds and flushes, so the new row has its id."""
    return base.add(uow, repo)


def save(uow: UnitOfWork, repo: LocalRepository) -> LocalRepository:
    return base.save(uow, repo)


def add_version(uow: UnitOfWork, version: RepositoryVersion) -> RepositoryVersion:
    return base.add(uow, version)


def lock(uow: UnitOfWork, repo_id: int) -> LocalRepository | None:
    """One new version at a time per repository: lock its row and return it fresh."""
    return base.get_for_update(uow, LocalRepository, repo_id)


def delete(uow: UnitOfWork, repo: LocalRepository) -> None:
    base.delete(uow, repo)


def linked_project_name(uow: UnitOfWork, repo_id: int) -> str | None:
    """Name of the project created from this local repository, if any (FR4.11)."""
    return orm(uow).scalar(select(M.Project.name).where(M.Project.local_repository_id == repo_id))


def version_scan_numbers(uow: UnitOfWork, repo_id: int) -> dict[int, list[int]]:
    """FR3.20: scan numbers that used each version, from the version each scan recorded."""
    rows = (
        orm(uow)
        .execute(
            select(M.Scan.head_revision, M.Scan.scan_number)
            .join(M.Project, M.Project.id == M.Scan.project_id)
            .where(M.Project.local_repository_id == repo_id, M.Scan.head_revision.is_not(None))
            .order_by(M.Scan.scan_number)
        )
        .all()
    )
    used: dict[int, list[int]] = {}
    for revision, number in rows:
        if revision.startswith("v") and revision[1:].isdigit():
            used.setdefault(int(revision[1:]), []).append(number)
    return used
