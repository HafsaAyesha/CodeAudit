"""Data access for local repositories and their versions (SDS 3.5.5, 3.5.6)."""

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.persistence.database.models import LocalRepository, Project, RepositoryVersion, Scan


def owned(db: Session, user_id: int, repo_id: int) -> LocalRepository | None:
    """The repository with its versions, only if it belongs to the user (SEC-1)."""
    return db.scalar(
        select(LocalRepository)
        .where(LocalRepository.id == repo_id, LocalRepository.user_id == user_id)
        .options(selectinload(LocalRepository.versions))
    )


def get(db: Session, repo_id: int) -> LocalRepository | None:
    return db.get(LocalRepository, repo_id)


def list_for_user(db: Session, user_id: int) -> list[LocalRepository]:
    return list(
        db.scalars(
            select(LocalRepository)
            .where(LocalRepository.user_id == user_id)
            .options(selectinload(LocalRepository.versions))
            .order_by(LocalRepository.created_at.desc())
        ).all()
    )


def name_taken(db: Session, user_id: int, name: str) -> bool:
    return (
        db.scalar(
            select(LocalRepository.id).where(
                LocalRepository.user_id == user_id, LocalRepository.name == name
            )
        )
        is not None
    )


def add(db: Session, repo: LocalRepository) -> LocalRepository:
    """Adds and flushes, so the new row has its id."""
    db.add(repo)
    db.flush()
    return repo


def add_version(db: Session, version: RepositoryVersion) -> RepositoryVersion:
    db.add(version)
    return version


def lock(db: Session, repo: LocalRepository) -> None:
    """One new version at a time per repository: lock its row and reload it."""
    db.execute(select(LocalRepository.id).where(LocalRepository.id == repo.id).with_for_update())
    db.refresh(repo)


def delete(db: Session, repo: LocalRepository) -> None:
    db.delete(repo)


def linked_project_name(db: Session, repo_id: int) -> str | None:
    """Name of the project created from this local repository, if any (FR4.11)."""
    return db.scalar(select(Project.name).where(Project.local_repository_id == repo_id))


def version_scan_numbers(db: Session, repo_id: int) -> dict[int, list[int]]:
    """FR3.20: scan numbers that used each version, from the version each scan recorded."""
    rows = db.execute(
        select(Scan.head_revision, Scan.scan_number)
        .join(Project, Project.id == Scan.project_id)
        .where(Project.local_repository_id == repo_id, Scan.head_revision.is_not(None))
        .order_by(Scan.scan_number)
    ).all()
    used: dict[int, list[int]] = {}
    for revision, number in rows:
        if revision.startswith("v") and revision[1:].isdigit():
            used.setdefault(int(revision[1:]), []).append(number)
    return used
