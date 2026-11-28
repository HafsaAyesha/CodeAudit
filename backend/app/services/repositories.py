"""Rules shared by repository sources and the features built on them."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import LocalRepository, Project


def linked_project_name(db: Session, repo: LocalRepository) -> str | None:
    """Name of the project created from this local repository, if any (FR4.11)."""
    return db.scalar(select(Project.name).where(Project.local_repository_id == repo.id))


def cancel_unfinished_fix_work(db: Session, repo: LocalRepository) -> None:
    """FR3.19: a new version cancels unfinished fix requests and validations for the previous
    version. Validations arrive in Milestone 9."""
    from app.services.fixes import cancel_for_new_version

    cancel_for_new_version(db, repo.id)
