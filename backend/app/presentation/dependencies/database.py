"""Request-scoped unit of work.

``main.py`` injects the factory at startup (``configure``), so this layer never imports the
persistence layer itself."""

from collections.abc import Callable, Iterator

from app.business.transactions import UnitOfWork

_factory: Callable[[], UnitOfWork] | None = None


def configure(factory: Callable[[], UnitOfWork]) -> None:
    global _factory
    _factory = factory


def get_uow() -> Iterator[UnitOfWork]:
    """FastAPI dependency: one unit of work per request, closed afterwards."""
    if _factory is None:
        raise RuntimeError("presentation.dependencies.database.configure() was not called")
    uow = _factory()
    try:
        yield uow
    finally:
        uow.close()
