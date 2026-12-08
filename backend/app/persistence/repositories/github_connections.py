"""Data access for GitHub connections (SDS 3.5.4): one per user."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.persistence.database.models import GitHubConnection


def for_user(db: Session, user_id: int) -> GitHubConnection | None:
    return db.scalar(select(GitHubConnection).where(GitHubConnection.user_id == user_id))


def active_for_user(db: Session, user_id: int) -> GitHubConnection | None:
    """The user's connection, only while GitHub still accepts it (status CONNECTED)."""
    conn = for_user(db, user_id)
    return conn if conn is not None and conn.status == "CONNECTED" else None


def save(db: Session, conn: GitHubConnection) -> GitHubConnection:
    db.add(conn)
    return conn


def delete(db: Session, conn: GitHubConnection) -> None:
    db.delete(conn)
