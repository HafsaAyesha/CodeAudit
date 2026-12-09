"""Generic data access shared by the repositories: load, add, save and delete entities."""

from app.persistence.database.unit_of_work import UnitOfWork, orm
from app.persistence.mappings import (
    ROW_FOR,
    copy_to_row,
    maybe,
    primary_key,
    refresh_entity,
    to_row,
)


def get[T](uow: UnitOfWork, cls: type[T], pk: object) -> T | None:
    return maybe(orm(uow).get(ROW_FOR[cls], pk))


def get_for_update[T](uow: UnitOfWork, cls: type[T], pk: object) -> T | None:
    return maybe(orm(uow).get(ROW_FOR[cls], pk, with_for_update=True, populate_existing=True))


def add[T](uow: UnitOfWork, entity: T) -> T:
    """Insert, flush and copy the generated id and defaults back into the entity."""
    row = to_row(entity)
    session = orm(uow)
    session.add(row)
    uow.flush()  # a unique-constraint violation becomes DuplicateRecord
    session.refresh(row)
    refresh_entity(entity, row)
    return entity


def save[T](uow: UnitOfWork, entity: T) -> T:
    """Write the entity's fields onto its row (UPDATE at the next flush or commit)."""
    session = orm(uow)
    pk = primary_key(entity)
    row = session.get(ROW_FOR[type(entity)], pk if len(pk) > 1 else pk[0])
    if row is None:
        raise LookupError(f"{type(entity).__name__} {pk} no longer exists")
    copy_to_row(entity, row)
    return entity


def save_and_refresh[T](uow: UnitOfWork, entity: T) -> T:
    """``save`` then flush and read back server-side values such as ``updated_at``."""
    session = orm(uow)
    save(uow, entity)
    pk = primary_key(entity)
    row = session.get(ROW_FOR[type(entity)], pk if len(pk) > 1 else pk[0])
    session.flush()
    session.refresh(row)
    refresh_entity(entity, row)
    return entity


def delete(uow: UnitOfWork, entity: object) -> None:
    session = orm(uow)
    pk = primary_key(entity)
    row = session.get(ROW_FOR[type(entity)], pk if len(pk) > 1 else pk[0])
    if row is not None:
        session.delete(row)
        session.flush()


def flush(uow: UnitOfWork) -> None:
    orm(uow).flush()
