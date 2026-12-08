"""Readiness of the services the API depends on."""

from app.business.transactions import UnitOfWork
from app.persistence.repositories import health as health_repo


def database_ready(uow: UnitOfWork) -> None:
    """Raises if the database cannot be reached."""
    health_repo.ping(uow)
