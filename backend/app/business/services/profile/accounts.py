"""Account lifecycle operations (FR3.6)."""

from datetime import UTC, datetime, timedelta

from app.business.entities import User
from app.business.services.fixes.validations import active_validation
from app.business.services.scans.scans import active_scan
from app.business.transactions import UnitOfWork
from app.core.config import get_settings
from app.persistence.repositories import fixes, projects, users
from app.persistence.storage.file_store import (
    get_store,
    user_index_prefix,
    user_prefix,
    user_uploads_prefix,
)


def hold_account_work_lock(uow: UnitOfWork, user_id: int) -> None:
    """Held until the current transaction ends, so the account can't be deleted meanwhile."""
    users.hold_account_work_lock(uow, user_id)


def account_has_running_work(uow: UnitOfWork, user: User) -> bool:
    """FR3.6: deletion is blocked while a scan, fix generation, validation or Pull Request
    creation runs.

    Scans and validations that stopped responding are expired by their own services. A fix
    still marked Generating after the same time limit is treated as stopped, so a lost worker
    job can't block deletion forever.
    """
    project_ids = projects.ids_for_user(uow, user.id)
    if any(active_scan(uow, pid) or active_validation(uow, pid) for pid in project_ids):
        return True
    limit = get_settings().scan_time_limit_seconds + 10 * 60
    cutoff = datetime.now(UTC) - timedelta(seconds=limit)
    if fixes.any_generating_since(uow, project_ids, cutoff):
        return True
    # Last, because active_scan may commit, which would release a lock taken earlier. When
    # the lock is free this transaction now holds it, so no Pull Request starts before the
    # deletion commits.
    return not users.try_account_work_lock(uow, user.id)


def delete_account(uow: UnitOfWork, user: User) -> None:
    """Delete the user and, through ON DELETE CASCADE, every row they own.

    Stored archives and saved Repository Indexes are removed too (FR3.6).
    """
    get_store(uow).delete_prefix(user_prefix(user.id))
    get_store(uow).delete_prefix(user_uploads_prefix(user.id))
    get_store(uow).delete_prefix(user_index_prefix(user.id))  # saved Repository Indexes
    users.delete(uow, user)
    uow.commit()
