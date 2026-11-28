"""Account lifecycle operations."""

from sqlalchemy.orm import Session

from app.models import User
from app.services.storage import get_store, user_prefix


def account_has_running_work(db: Session, user: User) -> bool:
    """FR3.6: deletion is blocked while scans, fix generation, validation or PR creation run.

    Extended as those features are added (Milestones 4, 8 and 9).
    """
    return False


def delete_account(db: Session, user: User) -> None:
    """Delete the user and, through ON DELETE CASCADE, every row they own.

    Stored archives are removed too (FR3.6).
    """
    get_store(db).delete_prefix(user_prefix(user.id))
    db.delete(user)
    db.commit()
