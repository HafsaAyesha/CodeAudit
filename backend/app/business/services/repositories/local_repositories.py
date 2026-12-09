"""Local Python repositories uploaded as ZIP archives (FR3.16 to FR3.21; MK3.3).

Archive checks are in persistence.filesystem.archives, stored files in
persistence.storage.file_store and the rows in persistence.repositories.local_repositories.
This service applies Module 1's rules.
"""

import re
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO

from app.business.entities import LocalRepository, RepositoryVersion, User
from app.business.exceptions import BusinessError, DuplicateRecord, ErrorKind
from app.business.services.fixes.fixes import cancel_for_new_version
from app.business.services.repositories.uploads import TOO_LARGE, assemble
from app.business.transactions import UnitOfWork
from app.core.config import get_settings
from app.persistence.filesystem.archives import ArchiveRejected, inspect_archive
from app.persistence.filesystem.workspace import receive_stream, temporary_directory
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
    versions: list[RepositoryVersion]  # newest first
    linked_project: str | None
    scan_numbers: dict[int, list[int]]  # FR3.20: version number -> scans that used it


class UploadRejected(Exception):
    """A complete upload in parts whose archive was rejected (E3.21)."""

    def __init__(self, parts_prefix: str, reason: str) -> None:
        super().__init__(reason)
        self.parts_prefix = parts_prefix


def detail(uow: UnitOfWork, repo: LocalRepository) -> RepositoryDetail:
    return RepositoryDetail(
        repo=repo,
        versions=repos.versions(uow, repo.id),
        linked_project=repos.linked_project_name(uow, repo.id),
        scan_numbers=repos.version_scan_numbers(uow, repo.id),
    )


def owned(uow: UnitOfWork, user: User, repo_id: int) -> LocalRepository:
    repo = repos.owned(uow, user.id, repo_id)
    if repo is None:  # also covers other users' repositories (SEC-1)
        raise BusinessError(ErrorKind.NOT_FOUND, "not_found", "Repository not found.")
    return repo


def list_for_user(uow: UnitOfWork, user: User) -> list[RepositoryDetail]:
    """FR3.16."""
    return [detail(uow, r) for r in repos.list_for_user(uow, user.id)]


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
    try:
        return receive_stream(incoming.content, workdir / "upload.zip", settings.upload_max_bytes)
    except ValueError as exc:
        raise ArchiveRejected(TOO_LARGE) from exc


def _receive_parts(uow: UnitOfWork, user_id: int, upload_id: str, workdir: Path) -> Path:
    try:
        return assemble(
            uow, user_id, upload_id, workdir / "upload.zip", get_settings().upload_max_bytes
        )
    except ValueError as exc:
        raise ArchiveRejected(TOO_LARGE) from exc
    except LookupError as exc:
        raise BusinessError(
            ErrorKind.INVALID, "validation_error", "The upload is incomplete. Try again."
        ) from exc


def _discard_parts(uow: UnitOfWork, exc: UploadRejected) -> None:
    """Roll back, delete the rejected upload's parts, and answer with the reason."""
    uow.rollback()
    get_store(uow).delete_prefix(exc.parts_prefix)
    uow.commit()
    raise BusinessError(ErrorKind.INVALID, "archive_rejected", str(exc)) from exc


def _store_version(
    uow: UnitOfWork,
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
    with temporary_directory("codeaudit-upload-") as tmp:
        assembled = False
        try:
            if incoming is not None:
                path = _receive(incoming, tmp)
            else:
                assert upload_id is not None
                path = _receive_parts(uow, repo.user_id, upload_id, tmp)
                assembled = True
            info = inspect_archive(path)
        except ArchiveRejected as exc:
            if assembled:  # a complete but rejected upload: its parts are of no further use
                assert upload_id is not None
                raise UploadRejected(upload_prefix(repo.user_id, upload_id), str(exc)) from exc
            raise BusinessError(ErrorKind.INVALID, "archive_rejected", str(exc)) from exc
        if upload_id:
            get_store(uow).delete_prefix(upload_prefix(repo.user_id, upload_id))
        # The key is built from ids only, never from the uploaded file name.
        key = f"{local_repo_prefix(repo.user_id, repo.id)}v{number}.zip"
        get_store(uow).put(key, path)
    previous = repo.archive_path
    repo.archive_path = key
    repo.latest_version = number
    repos.save(uow, repo)
    repos.add_version(
        uow,
        RepositoryVersion(
            local_repository_id=repo.id,
            version_number=number,
            archive_size_bytes=info.archive_size_bytes,
            extracted_size_bytes=info.extracted_size_bytes,
            python_file_count=info.python_file_count,
        ),
    )
    return previous if previous != key else None


def _drop_previous_archive(uow: UnitOfWork, key: str | None) -> None:
    """Only the latest archive is kept (FR3.20); removed once the new one is committed."""
    if key:
        get_store(uow).delete_prefix(key)
        uow.commit()


def create(
    uow: UnitOfWork,
    user: User,
    name: str,
    incoming: IncomingFile | None,
    upload_id: str | None,
) -> RepositoryDetail:
    """FR3.17, E3.20 to E3.22: validate, store and register as v1."""
    name = check_name(name)
    if repos.name_taken(uow, user.id, name):
        raise _name_taken()
    repo = LocalRepository(user_id=user.id, name=name, latest_version=1)
    try:
        repos.add(uow, repo)
        _store_version(uow, repo, incoming, 1, upload_id)
        uow.commit()
    except DuplicateRecord as exc:  # the same name was taken a moment ago
        raise _name_taken() from exc
    except UploadRejected as exc:
        _discard_parts(uow, exc)
    except BusinessError:
        uow.rollback()
        raise
    return detail(uow, owned(uow, user, repo.id))


def _cancel_unfinished_fix_work(uow: UnitOfWork, repo: LocalRepository) -> None:
    """FR3.19: a new version cancels unfinished fix requests and validations for the
    previous version."""
    cancel_for_new_version(uow, repo.id)


def add_version(
    uow: UnitOfWork,
    user: User,
    repo_id: int,
    incoming: IncomingFile | None,
    upload_id: str | None,
) -> RepositoryDetail:
    """FR3.19, E3.23: add the next version and cancel unfinished fix work for the previous."""
    repo = owned(uow, user, repo_id)
    repo = repos.lock(uow, repo.id)
    assert repo is not None
    try:
        previous = _store_version(uow, repo, incoming, repo.latest_version + 1, upload_id)
    except UploadRejected as exc:
        _discard_parts(uow, exc)
    _cancel_unfinished_fix_work(uow, repo)
    uow.commit()
    _drop_previous_archive(uow, previous)
    return detail(uow, owned(uow, user, repo.id))


def delete(uow: UnitOfWork, user: User, repo_id: int) -> None:
    """FR3.21: blocked while linked to a project (E3.26)."""
    repo = owned(uow, user, repo_id)
    if repos.linked_project_name(uow, repo.id):
        raise BusinessError(
            ErrorKind.CONFLICT, "linked_to_project", "Delete the linked project first."
        )
    get_store(uow).delete_prefix(local_repo_prefix(user.id, repo.id))
    repos.delete(uow, repo)
    uow.commit()
