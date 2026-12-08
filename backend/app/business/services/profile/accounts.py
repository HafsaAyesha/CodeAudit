"""Account lifecycle operations (FR3.6)."""

from datetime import UTC, datetime, timedelta

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.persistence.database.models import User
from app.persistence.repositories import fixes, projects, users
from app.persistence.storage.file_store import get_store, user_prefix, user_uploads_prefix


def hold_account_work_lock(db: Session, user_id: int) -> None:
    """Held until the current transaction ends, so the account can't be deleted meanwhile."""
    users.hold_account_work_lock(db, user_id)


def account_has_running_work(db: Session, user: User) -> bool:
    """FR3.6: deletion is blocked while a scan, fix generation, validation or Pull Request
    creation runs.

    Scans and validations that stopped responding are expired by their own services. A fix
    still marked Generating after the same time limit is treated as stopped, so a lost worker
    job can't block deletion forever.
    """
    from app.business.services.fixes.validations import active_validation
    from app.business.services.scans.scans import active_scan

    project_ids = projects.ids_for_user(db, user.id)
    if any(active_scan(db, pid) or active_validation(db, pid) for pid in project_ids):
        return True
    limit = get_settings().scan_time_limit_seconds + 10 * 60
    cutoff = datetime.now(UTC) - timedelta(seconds=limit)
    if fixes.any_generating_since(db, project_ids, cutoff):
        return True
    # Last, because active_scan may commit, which would release a lock taken earlier. When
    # the lock is free this transaction now holds it, so no Pull Request starts before the
    # deletion commits.
    return not users.try_account_work_lock(db, user.id)


def delete_account(db: Session, user: User) -> None:
    """Delete the user and, through ON DELETE CASCADE, every row they own.

    Stored archives are removed too (FR3.6).
    """
    get_store(db).delete_prefix(user_prefix(user.id))
    get_store(db).delete_prefix(user_uploads_prefix(user.id))
    users.delete(db, user)
    db.commit()
