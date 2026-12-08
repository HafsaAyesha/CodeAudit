"""Data access for GitHub connections (SDS 3.5.4): one per user."""

from sqlalchemy import select

from app.business.entities import GitHubConnection
from app.persistence.database import models as M
from app.persistence.database.unit_of_work import UnitOfWork, orm
from app.persistence.mappings import maybe
from app.persistence.repositories import base


def for_user(uow: UnitOfWork, user_id: int) -> GitHubConnection | None:
    return maybe(
        orm(uow).scalar(select(M.GitHubConnection).where(M.GitHubConnection.user_id == user_id))
    )


def active_for_user(uow: UnitOfWork, user_id: int) -> GitHubConnection | None:
    """The user's connection, only while GitHub still accepts it (status CONNECTED)."""
    conn = for_user(uow, user_id)
    return conn if conn is not None and conn.status == "CONNECTED" else None


def save(uow: UnitOfWork, conn: GitHubConnection) -> GitHubConnection:
    """Insert a new connection or update an existing one."""
    return base.add(uow, conn) if conn.id is None else base.save(uow, conn)


def delete(uow: UnitOfWork, conn: GitHubConnection) -> None:
    base.delete(uow, conn)
