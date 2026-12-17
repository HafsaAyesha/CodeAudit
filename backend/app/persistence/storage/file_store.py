"""Private file storage for uploaded repository archives and saved Repository Indexes
(Repository Storage, SDS 3.5).

Two backends share one interface: a local directory for development and PostgreSQL for
production. Stored files are never executed; the worker only extracts them into a temporary
workspace for static analysis.
"""

import os
import shutil
import uuid
from pathlib import Path
from typing import Protocol

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.persistence.database.models import StoredFile
from app.persistence.database.unit_of_work import UnitOfWork, orm
from app.persistence.filesystem.workspace import temporary_directory


class FileStore(Protocol):
    def put(self, key: str, source: Path) -> None: ...
    def get_to(self, key: str, dest: Path) -> None: ...
    def delete_prefix(self, prefix: str) -> None: ...
    def keys(self, prefix: str) -> list[str]: ...
    def total_size(self, prefix: str) -> int: ...


def _check_key(key: str) -> str:
    if not key or key.startswith("/") or ".." in key.split("/"):
        raise ValueError(f"Invalid storage key: {key!r}")
    return key


class LocalFileStore:
    def __init__(self, root: str) -> None:
        self.root = Path(root)

    def _path(self, key: str) -> Path:
        return self.root / _check_key(key)

    def put(self, key: str, source: Path) -> None:
        # Copy to a temporary file in the same folder, then rename it into place, so an
        # interrupted copy never leaves a half-written file under the key.
        dest = self._path(key)
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_name(f".{dest.name}.{uuid.uuid4().hex}.tmp")
        try:
            shutil.copyfile(source, tmp)
            os.replace(tmp, dest)
        finally:
            tmp.unlink(missing_ok=True)

    def get_to(self, key: str, dest: Path) -> None:
        shutil.copyfile(self._path(key), dest)

    def delete_prefix(self, prefix: str) -> None:
        target = self._path(prefix.rstrip("/"))
        if target.is_dir():
            shutil.rmtree(target, ignore_errors=True)
        elif target.exists():
            target.unlink()

    def keys(self, prefix: str) -> list[str]:
        base = self._path(prefix.rstrip("/"))
        if base.is_file() and not prefix.endswith("/"):
            return [prefix]
        if not base.is_dir():
            return []
        return sorted(
            f"{prefix.rstrip('/')}/{p.relative_to(base).as_posix()}"
            for p in base.rglob("*")
            if p.is_file()
        )

    def total_size(self, prefix: str) -> int:
        return sum(self._path(k).stat().st_size for k in self.keys(prefix))


class DatabaseFileStore:
    def __init__(self, db: Session) -> None:
        self.db = db

    def put(self, key: str, source: Path) -> None:
        data = Path(source).read_bytes()
        existing = self.db.get(StoredFile, _check_key(key))
        if existing:
            existing.data, existing.size_bytes = data, len(data)
        else:
            self.db.add(StoredFile(key=key, data=data, size_bytes=len(data)))
        self.db.flush()

    def get_to(self, key: str, dest: Path) -> None:
        data = self.db.scalar(select(StoredFile.data).where(StoredFile.key == _check_key(key)))
        if data is None:
            raise FileNotFoundError(key)
        Path(dest).write_bytes(data)

    def delete_prefix(self, prefix: str) -> None:
        _check_key(prefix.rstrip("/"))
        self.db.execute(delete(StoredFile).where(StoredFile.key.startswith(prefix)))

    def keys(self, prefix: str) -> list[str]:
        _check_key(prefix.rstrip("/"))
        return list(
            self.db.scalars(
                select(StoredFile.key)
                .where(StoredFile.key.startswith(prefix))
                .order_by(StoredFile.key)
            )
        )

    def total_size(self, prefix: str) -> int:
        _check_key(prefix.rstrip("/"))
        return int(
            self.db.scalar(
                select(func.coalesce(func.sum(StoredFile.size_bytes), 0)).where(
                    StoredFile.key.startswith(prefix)
                )
            )
        )


def get_store(uow: UnitOfWork) -> FileStore:
    settings = get_settings()
    if settings.storage_backend == "database":
        return DatabaseFileStore(orm(uow))
    return LocalFileStore(settings.storage_dir)


def put_bytes(store: FileStore, key: str, data: bytes) -> None:
    with temporary_directory("codeaudit-part-") as tmp:
        path = tmp / "part"
        path.write_bytes(data)
        store.put(key, path)


def get_bytes(store: FileStore, key: str) -> bytes | None:
    """A stored file's content, or None when the key holds nothing."""
    with temporary_directory("codeaudit-get-") as tmp:
        path = tmp / "file"
        try:
            store.get_to(key, path)
        except FileNotFoundError:
            return None
        return path.read_bytes()


def join_parts(store: FileStore, keys: list[str], dest: Path, max_bytes: int) -> Path:
    """Concatenate stored parts into ``dest``; ValueError once past ``max_bytes``."""
    size = 0
    with open(dest, "wb") as out, temporary_directory("codeaudit-part-") as tmp:
        part = tmp / "part"
        for key in keys:
            store.get_to(key, part)
            data = part.read_bytes()
            size += len(data)
            if size > max_bytes:
                raise ValueError("too large")
            out.write(data)
    return dest


def local_repo_prefix(user_id: int, repo_id: int) -> str:
    return f"local/{user_id}/{repo_id}/"


def user_prefix(user_id: int) -> str:
    return f"local/{user_id}/"


def upload_prefix(user_id: int, upload_id: str) -> str:
    return f"uploads/{user_id}/{upload_id}/"


def user_uploads_prefix(user_id: int) -> str:
    return f"uploads/{user_id}/"


def index_key(user_id: int, project_id: int) -> str:
    """Where a project's saved Repository Index is kept (SDS 3.5.8 index_path)."""
    return f"{index_prefix(user_id, project_id)}index.json"


def index_prefix(user_id: int, project_id: int) -> str:
    return f"index/{user_id}/{project_id}/"


def user_index_prefix(user_id: int) -> str:
    return f"index/{user_id}/"
