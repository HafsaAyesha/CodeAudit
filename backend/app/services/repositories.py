"""Rules shared by repository sources and the features built on them."""

from sqlalchemy.orm import Session

from app.models import LocalRepository


def linked_project_name(db: Session, repo: LocalRepository) -> str | None:
    """Name of the project created from this local repository, if any.

    Projects arrive in Milestone 3; until then no repository is linked.
    """
    return None


def cancel_unfinished_fix_work(db: Session, repo: LocalRepository) -> None:
    """FR3.19: a new version cancels unfinished fix requests and validations for the previous
    version. Fix suggestions arrive in Milestone 8; until then there is nothing to cancel."""
    return None
