"""Account lifecycle operations."""

from sqlalchemy.orm import Session

from app.models import User
from app.services.storage import get_store, user_prefix, user_uploads_prefix


def account_has_running_work(db: Session, user: User) -> bool:
    """FR3.6: deletion is blocked while scans, fix generation, validation or PR creation run.

    Fix generation, validation and PR creation are added in Milestones 8 and 9.
    """
    from sqlalchemy import select

    from app.models import Project
    from app.services.scans import active_scan

    project_ids = db.scalars(select(Project.id).where(Project.user_id == user.id)).all()
    return any(active_scan(db, pid) is not None for pid in project_ids)


def delete_account(db: Session, user: User) -> None:
    """Delete the user and, through ON DELETE CASCADE, every row they own.

    Stored archives are removed too (FR3.6).
    """
    get_store(db).delete_prefix(user_prefix(user.id))
    get_store(db).delete_prefix(user_uploads_prefix(user.id))
    db.delete(user)
    db.commit()
