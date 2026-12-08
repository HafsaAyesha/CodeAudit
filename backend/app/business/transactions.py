"""The unit of work that business services receive.

Presentation and workers get one per request or task and pass it to the services, which
decide when to commit. The API receives it through its request dependency (configured at
startup); worker tasks open one with ``new_unit_of_work``."""

from app.persistence.database.unit_of_work import UnitOfWork, open_unit_of_work


def new_unit_of_work() -> UnitOfWork:
    """A unit of work for a background task; use it as a context manager."""
    return open_unit_of_work()


__all__ = ["UnitOfWork", "new_unit_of_work"]
