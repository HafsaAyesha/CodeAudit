"""Rules shared by repository sources and the features built on them."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import LocalRepository, Project, Scan


def linked_project_name(db: Session, repo: LocalRepository) -> str | None:
    """Name of the project created from this local repository, if any (FR4.11)."""
    return db.scalar(select(Project.name).where(Project.local_repository_id == repo.id))


def version_scan_numbers(db: Session, repo: LocalRepository) -> dict[int, list[int]]:
    """FR3.20: scan numbers that used each version, from the version each scan recorded."""
    rows = db.execute(
        select(Scan.head_revision, Scan.scan_number)
        .join(Project, Project.id == Scan.project_id)
        .where(Project.local_repository_id == repo.id, Scan.head_revision.is_not(None))
        .order_by(Scan.scan_number)
    ).all()
    used: dict[int, list[int]] = {}
    for revision, number in rows:
        if revision.startswith("v") and revision[1:].isdigit():
            used.setdefault(int(revision[1:]), []).append(number)
    return used


def github_projects_by_repo(db: Session, user_id: int) -> dict[int, str]:
    """FR3.12 / MK3.2 "In project": the user's project for each GitHub repository id."""
    rows = db.execute(
        select(Project.github_repo_id, Project.name)
        .where(Project.user_id == user_id, Project.github_repo_id.is_not(None))
        .order_by(Project.created_at)
    ).all()
    projects: dict[int, str] = {}
    for repo_id, name in rows:
        projects.setdefault(repo_id, name)  # the earliest, if several
    return projects


def cancel_unfinished_fix_work(db: Session, repo: LocalRepository) -> None:
    """FR3.19: a new version cancels unfinished fix requests and validations for the previous
    version. Validations arrive in Milestone 9."""
    from app.services.fixes import cancel_for_new_version

    cancel_for_new_version(db, repo.id)
