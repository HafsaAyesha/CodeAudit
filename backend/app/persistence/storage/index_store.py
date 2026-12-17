"""Saved Repository Index blobs in Repository Storage (M5, SDS 3.5 and 3.5.8).

Every save gets a new key, so the previous index is never overwritten while the new one is
written. Keys live under ``index/{user_id}/{project_id}/``; old and orphaned blobs are
removed with ``delete_others`` once the project points at the new key.
"""

import uuid

from app.persistence.database.unit_of_work import UnitOfWork
from app.persistence.storage.file_store import (
    get_bytes,
    get_store,
    index_prefix,
    put_bytes,
    user_index_prefix,
)


def write(uow: UnitOfWork, user_id: int, project_id: int, data: bytes) -> str:
    """Store ``data`` under a new key and return the key."""
    key = f"{index_prefix(user_id, project_id)}{uuid.uuid4().hex}.json.gz"
    put_bytes(get_store(uow), key, data)
    return key


def read(uow: UnitOfWork, key: str) -> bytes:
    """The blob under ``key``. Raises FileNotFoundError when nothing is stored there."""
    data = get_bytes(get_store(uow), key)
    if data is None:
        raise FileNotFoundError(key)
    return data


def delete(uow: UnitOfWork, key: str) -> None:
    get_store(uow).delete_prefix(key)


def delete_others(uow: UnitOfWork, user_id: int, project_id: int, keep_key: str | None) -> None:
    """Remove every blob under the project's prefix except ``keep_key``."""
    store = get_store(uow)
    for key in store.keys(index_prefix(user_id, project_id)):
        if key != keep_key:
            store.delete_prefix(key)


def delete_project_indexes(uow: UnitOfWork, user_id: int, project_id: int) -> None:
    get_store(uow).delete_prefix(index_prefix(user_id, project_id))


def delete_user_indexes(uow: UnitOfWork, user_id: int) -> None:
    get_store(uow).delete_prefix(user_index_prefix(user_id))
