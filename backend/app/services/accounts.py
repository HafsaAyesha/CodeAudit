"""Account lifecycle operations."""

from sqlalchemy.orm import Session

from app.models import User


def account_has_running_work(db: Session, user: User) -> bool:
    """FR3.6: deletion is blocked while scans, fix generation, validation or PR creation run.

    Extended as those features are added (Milestones 4, 8 and 9).
    """
    return False


def delete_account(db: Session, user: User) -> None:
    """Delete the user and, through ON DELETE CASCADE, every row they own.

    Stored archives and saved indexes on disk are removed here too once uploads exist (M2).
    """
    db.delete(user)
    db.commit()
