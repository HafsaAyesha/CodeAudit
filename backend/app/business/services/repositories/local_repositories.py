"""Local Python repositories uploaded as ZIP archives (FR3.16 to FR3.21; MK3.3).

Archive checks are in persistence.filesystem.archives, stored files in
persistence.storage.file_store and the rows in persistence.repositories.local_repositories.
This service applies Module 1's rules.
"""

import re
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.business.exceptions import BusinessError, ErrorKind
from app.business.services.repositories.uploads import TOO_LARGE, assemble
from app.core.config import get_settings
from app.persistence.database.models import LocalRepository, RepositoryVersion, User
from app.persistence.filesystem.archives import ArchiveRejected, inspect_archive
from app.persistence.repositories import local_repositories as repos
from app.persistence.storage.file_store import get_store, local_repo_prefix, upload_prefix

NAME_TAKEN_MESSAGE = "You already have a repository with this name."
NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._ -]{0,99}$")


def _name_taken() -> BusinessError:
    return BusinessError(
        ErrorKind.CONFLICT, "name_taken", NAME_TAKEN_MESSAGE, fields={"name": NAME_TAKEN_MESSAGE}
    )


@dataclass
class IncomingFile:
    """A file sent in one request: its name as the browser gave it, and its content."""

    filename: str | None
    content: BinaryIO


@dataclass
class RepositoryDetail:
    """A repository with what MK3.3 shows beside it."""

    repo: LocalRepository
    linked_project: str | None
    scan_numbers: dict[int, list[int]]  # FR3.20: version number -> scans that used it


class UploadRejected(Exception):
    """A complete upload in parts whose archive was rejected (E3.21)."""

    def __init__(self, parts_prefix: str, reason: str) -> None:
        super().__init__(reason)
        self.parts_prefix = parts_prefix


def detail(db: Session, repo: LocalRepository) -> RepositoryDetail:
    return RepositoryDetail(
        repo=repo,
        linked_project=repos.linked_project_name(db, repo.id),
        scan_numbers=repos.version_scan_numbers(db, repo.id),
    )


def owned(db: Session, user: User, repo_id: int) -> LocalRepository:
    repo = repos.owned(db, user.id, repo_id)
    if repo is None:  # also covers other users' repositories (SEC-1)
        raise BusinessError(ErrorKind.NOT_FOUND, "not_found", "Repository not found.")
    return repo


def list_for_user(db: Session, user: User) -> list[RepositoryDetail]:
    """FR3.16."""
    return [detail(db, r) for r in repos.list_for_user(db, user.id)]


def check_name(name: str) -> str:
    name = name.strip()
    if not NAME_RE.match(name):
        raise BusinessError(
            ErrorKind.INVALID,
            "validation_error",
            "Please correct the highlighted fields.",
            fields={"name": "Use 1 to 100 letters, numbers, spaces, dots, dashes or underscores."},
        )
    return name


def _receive(incoming: IncomingFile, workdir: Path) -> Path:
    """Copy the upload to disk, stopping as soon as it passes the size limit (E3.19)."""
    settings = get_settings()
    if not (incoming.filename or "").lower().endswith(".zip"):
        raise ArchiveRejected("Only .zip files are accepted.")
    dest = workdir / "upload.zip"
    size = 0
    with open(dest, "wb") as out:
        while chunk := incoming.content.read(1024 * 1024):
            size += len(chunk)
            if size > settings.upload_max_bytes:
                raise ArchiveRejected(TOO_LARGE)
            out.write(chunk)
    return dest


def _receive_parts(db: Session, user_id: int, upload_id: str, workdir: Path) -> Path:
    try:
        return assemble(
            db, user_id, upload_id, workdir / "upload.zip", get_settings().upload_max_bytes
        )
    except ValueError as exc:
        raise ArchiveRejected(TOO_LARGE) from exc
    except LookupError as exc:
        raise BusinessError(
            ErrorKind.INVALID, "validation_error", "The upload is incomplete. Try again."
        ) from exc


def _discard_parts(db: Session, exc: UploadRejected) -> None:
    """Roll back, delete the rejected upload's parts, and answer with the reason."""
    db.rollback()
    get_store(db).delete_prefix(exc.parts_prefix)
    db.commit()
    raise BusinessError(ErrorKind.INVALID, "archive_rejected", str(exc)) from exc


def _store_version(
    db: Session,
    repo: LocalRepository,
    incoming: IncomingFile | None,
    number: int,
    upload_id: str | None = None,
) -> str | None:
    """Check and store the archive as version `number`. Returns the previous archive's key,
    which the caller deletes only after the new version is committed (FR3.19: the current
    version stays intact until the new one is accepted)."""
    if incoming is None and not upload_id:
        raise BusinessError(
            ErrorKind.INVALID, "validation_error", "Please correct the highlighted fields.",
            fields={"file": "Choose a .zip file."},
        )  # fmt: skip
    with tempfile.TemporaryDirectory(prefix="codeaudit-upload-") as tmp:
        assembled = False
        try:
            if incoming is not None:
                path = _receive(incoming, Path(tmp))
            else:
                assert upload_id is not None
                path = _receive_parts(db, repo.user_id, upload_id, Path(tmp))
                assembled = True
            info = inspect_archive(path)
        except ArchiveRejected as exc:
            if assembled:  # a complete but rejected upload: its parts are of no further use
                assert upload_id is not None
                raise UploadRejected(upload_prefix(repo.user_id, upload_id), str(exc)) from exc
            raise BusinessError(ErrorKind.INVALID, "archive_rejected", str(exc)) from exc
        if upload_id:
            get_store(db).delete_prefix(upload_prefix(repo.user_id, upload_id))
        # The key is built from ids only, never from the uploaded file name.
        key = f"{local_repo_prefix(repo.user_id, repo.id)}v{number}.zip"
        get_store(db).put(key, path)
    previous = repo.archive_path
    repo.archive_path = key
    repo.latest_version = number
    repos.add_version(
        db,
        RepositoryVersion(
            local_repository_id=repo.id,
            version_number=number,
            archive_size_bytes=info.archive_size_bytes,
            extracted_size_bytes=info.extracted_size_bytes,
            python_file_count=info.python_file_count,
        ),
    )
    return previous if previous != key else None


def _drop_previous_archive(db: Session, key: str | None) -> None:
    """Only the latest archive is kept (FR3.20); removed once the new one is committed."""
    if key:
        get_store(db).delete_prefix(key)
        db.commit()


def create(
    db: Session,
    user: User,
    name: str,
    incoming: IncomingFile | None,
    upload_id: str | None,
) -> RepositoryDetail:
    """FR3.17, E3.20 to E3.22: validate, store and register as v1."""
    name = check_name(name)
    if repos.name_taken(db, user.id, name):
        raise _name_taken()
    repo = LocalRepository(user_id=user.id, name=name, latest_version=1)
    try:
        repos.add(db, repo)
        _store_version(db, repo, incoming, 1, upload_id)
        db.commit()
    except IntegrityError as exc:  # the same name was taken a moment ago
        db.rollback()
        raise _name_taken() from exc
    except UploadRejected as exc:
        _discard_parts(db, exc)
    except BusinessError:
        db.rollback()
        raise
    return detail(db, owned(db, user, repo.id))


def _cancel_unfinished_fix_work(db: Session, repo: LocalRepository) -> None:
    """FR3.19: a new version cancels unfinished fix requests and validations for the
    previous version."""
    from app.business.services.fixes.fixes import cancel_for_new_version

    cancel_for_new_version(db, repo.id)


def add_version(
    db: Session,
    user: User,
    repo_id: int,
    incoming: IncomingFile | None,
    upload_id: str | None,
) -> RepositoryDetail:
    """FR3.19, E3.23: add the next version and cancel unfinished fix work for the previous."""
    repo = owned(db, user, repo_id)
    repos.lock(db, repo)
    try:
        previous = _store_version(db, repo, incoming, repo.latest_version + 1, upload_id)
    except UploadRejected as exc:
        _discard_parts(db, exc)
    _cancel_unfinished_fix_work(db, repo)
    db.commit()
    _drop_previous_archive(db, previous)
    db.expire(repo)
    return detail(db, owned(db, user, repo.id))


def delete(db: Session, user: User, repo_id: int) -> None:
    """FR3.21: blocked while linked to a project (E3.26)."""
    repo = owned(db, user, repo_id)
    if repos.linked_project_name(db, repo.id):
        raise BusinessError(
            ErrorKind.CONFLICT, "linked_to_project", "Delete the linked project first."
        )
    get_store(db).delete_prefix(local_repo_prefix(user.id, repo.id))
    repos.delete(db, repo)
    db.commit()
