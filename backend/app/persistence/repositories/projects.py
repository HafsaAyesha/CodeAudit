"""Data access for projects (SDS 3.5.7), as far as other layers need it."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.persistence.database.models import Project


def ids_for_user(db: Session, user_id: int) -> list[int]:
    return list(db.scalars(select(Project.id).where(Project.user_id == user_id)).all())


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
