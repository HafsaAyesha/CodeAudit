"""Database reachability check for the readiness probe."""

from sqlalchemy import text

from app.persistence.database.unit_of_work import UnitOfWork, orm


def ping(uow: UnitOfWork) -> None:
    orm(uow).execute(text("SELECT 1"))
