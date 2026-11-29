"""Account lifecycle operations."""

from datetime import UTC, datetime, timedelta

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models import FixSuggestion, Project, User
from app.services.storage import get_store, user_prefix, user_uploads_prefix

# Advisory-lock namespace for work that must not overlap with deleting the account. A Pull
# Request is created inside one API request, so it has no stored status to check; it holds
# this lock (keyed by user id) for its transaction instead.
_ACCOUNT_WORK_LOCK = 0x0CA1


def hold_account_work_lock(db: Session, user_id: int) -> None:
    """Held until the current transaction ends, so the account can't be deleted meanwhile."""
    db.execute(
        text("SELECT pg_advisory_xact_lock(:ns, :uid)"),
        {"ns": _ACCOUNT_WORK_LOCK, "uid": user_id},
    )


def _account_work_in_progress(db: Session, user_id: int) -> bool:
    """True while another transaction holds the lock (a Pull Request is being created)."""
    free = db.scalar(
        text("SELECT pg_try_advisory_xact_lock(:ns, :uid)"),
        {"ns": _ACCOUNT_WORK_LOCK, "uid": user_id},
    )
    return not free


def account_has_running_work(db: Session, user: User) -> bool:
    """FR3.6: deletion is blocked while a scan, fix generation, validation or Pull Request
    creation runs.

    Scans and validations that stopped responding are expired by their own services. A fix
    still marked Generating after the same time limit is treated as stopped, so a lost worker
    job can't block deletion forever.
    """
    from app.services.scans import active_scan
    from app.services.validations import active_validation

    project_ids = db.scalars(select(Project.id).where(Project.user_id == user.id)).all()
    if any(active_scan(db, pid) or active_validation(db, pid) for pid in project_ids):
        return True
    limit = get_settings().scan_time_limit_seconds + 10 * 60
    cutoff = datetime.now(UTC) - timedelta(seconds=limit)
    generating = db.scalar(
        select(FixSuggestion.id)
        .where(
            FixSuggestion.project_id.in_(project_ids),
            FixSuggestion.status == "GENERATING",
            FixSuggestion.updated_at >= cutoff,
        )
        .limit(1)
    )
    if generating is not None:
        return True
    # Last, because active_scan may commit, which would release a lock taken earlier. When
    # the lock is free this transaction now holds it, so no Pull Request starts before the
    # deletion commits.
    return _account_work_in_progress(db, user.id)


def delete_account(db: Session, user: User) -> None:
    """Delete the user and, through ON DELETE CASCADE, every row they own.

    Stored archives are removed too (FR3.6).
    """
    get_store(db).delete_prefix(user_prefix(user.id))
    get_store(db).delete_prefix(user_uploads_prefix(user.id))
    db.delete(user)
    db.commit()
