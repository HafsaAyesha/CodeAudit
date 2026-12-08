"""Unit of work: one database transaction for one request or one background task.

Business code receives a ``UnitOfWork`` and decides when to ``commit``; only the persistence
layer (repositories, via ``orm``) touches the SQLAlchemy session inside it."""

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.business.exceptions import DuplicateRecord
from app.persistence.database.session import get_sessionmaker

UNIQUE_VIOLATION = "23505"


def _is_duplicate(exc: IntegrityError) -> bool:
    return getattr(exc.orig, "sqlstate", None) == UNIQUE_VIOLATION


class UnitOfWork:
    def __init__(self, session: Session) -> None:
        self._orm_session = session

    def commit(self) -> None:
        """Commit; a unique-constraint violation rolls back and raises ``DuplicateRecord``."""
        try:
            self._orm_session.commit()
        except IntegrityError as exc:
            if not _is_duplicate(exc):
                raise
            self._orm_session.rollback()
            raise DuplicateRecord(str(exc.orig)) from exc

    def flush(self) -> None:
        """Send pending writes now (inside the transaction), translating duplicates too."""
        try:
            self._orm_session.flush()
        except IntegrityError as exc:
            if not _is_duplicate(exc):
                raise
            self._orm_session.rollback()
            raise DuplicateRecord(str(exc.orig)) from exc

    def rollback(self) -> None:
        self._orm_session.rollback()

    def close(self) -> None:
        self._orm_session.close()

    def __enter__(self) -> "UnitOfWork":
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()


def orm(uow: UnitOfWork) -> Session:
    """The SQLAlchemy session behind a unit of work. Persistence code only."""
    return uow._orm_session


def open_unit_of_work() -> UnitOfWork:
    return UnitOfWork(get_sessionmaker()())
