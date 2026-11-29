"""Local repository uploads and versions (MK3.3, FR3.16 to FR3.21, FR10.1, FR10.2)."""

import re
import tempfile
from datetime import datetime
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, UploadFile
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app.api.deps import current_user
from app.api.routes.uploads import assemble
from app.core.config import get_settings
from app.core.db import get_db
from app.core.errors import ApiError
from app.models import LocalRepository, RepositoryVersion, User
from app.services.archives import ArchiveRejected, inspect_archive
from app.services.repositories import (
    cancel_unfinished_fix_work,
    linked_project_name,
    version_scan_numbers,
)
from app.services.storage import get_store, local_repo_prefix, upload_prefix

router = APIRouter(prefix="/local-repositories", tags=["local repositories"])

NAME_TAKEN = ApiError(
    409,
    "name_taken",
    "You already have a repository with this name.",
    fields={"name": "You already have a repository with this name."},
)
NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._ -]{0,99}$")


class VersionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    version_number: int
    archive_size_bytes: int
    extracted_size_bytes: int
    python_file_count: int
    uploaded_at: datetime
    scan_numbers: list[int] = []  # FR3.20: scans that used this version


class LocalRepositoryOut(BaseModel):
    id: int
    name: str
    latest_version: int
    created_at: datetime
    linked_project: str | None
    current: VersionOut
    versions: list[VersionOut]


def _out(db: Session, repo: LocalRepository) -> LocalRepositoryOut:
    used = version_scan_numbers(db, repo)
    versions = [
        VersionOut.model_validate(v).model_copy(
            update={"scan_numbers": used.get(v.version_number, [])}
        )
        for v in repo.versions
    ]
    return LocalRepositoryOut(
        id=repo.id,
        name=repo.name,
        latest_version=repo.latest_version,
        created_at=repo.created_at,
        linked_project=linked_project_name(db, repo),
        current=versions[0],
        versions=versions,
    )


def _owned(db: Session, user: User, repo_id: int) -> LocalRepository:
    repo = db.scalar(
        select(LocalRepository)
        .where(LocalRepository.id == repo_id, LocalRepository.user_id == user.id)
        .options(selectinload(LocalRepository.versions))
    )
    if repo is None:  # also covers other users' repositories (SEC-1)
        raise ApiError(404, "not_found", "Repository not found.")
    return repo


def _check_name(name: str) -> str:
    name = name.strip()
    if not NAME_RE.match(name):
        raise ApiError(
            422,
            "validation_error",
            "Please correct the highlighted fields.",
            fields={"name": "Use 1 to 100 letters, numbers, spaces, dots, dashes or underscores."},
        )
    return name


def _receive(upload: UploadFile, workdir: Path) -> Path:
    """Copy the upload to disk, stopping as soon as it passes the size limit."""
    settings = get_settings()
    if not (upload.filename or "").lower().endswith(".zip"):
        raise ArchiveRejected("Only .zip files are accepted.")
    dest = workdir / "upload.zip"
    size = 0
    with open(dest, "wb") as out:
        while chunk := upload.file.read(1024 * 1024):
            size += len(chunk)
            if size > settings.upload_max_bytes:
                raise ArchiveRejected("This archive is larger than 50 MB.")
            out.write(chunk)
    return dest


def _receive_parts(db: Session, user_id: int, upload_id: str, workdir: Path) -> Path:
    try:
        return assemble(
            db, user_id, upload_id, workdir / "upload.zip", get_settings().upload_max_bytes
        )
    except ValueError as exc:
        raise ArchiveRejected("This archive is larger than 50 MB.") from exc
    except LookupError as exc:
        raise ApiError(422, "validation_error", "The upload is incomplete. Try again.") from exc


class UploadRejected(Exception):
    """A complete upload in parts whose archive was rejected (E3.21)."""

    def __init__(self, parts_prefix: str, reason: str) -> None:
        super().__init__(reason)
        self.parts_prefix = parts_prefix


def _discard_parts(db: Session, exc: UploadRejected) -> None:
    """Roll back, delete the rejected upload's parts, and answer with the reason."""
    db.rollback()
    get_store(db).delete_prefix(exc.parts_prefix)
    db.commit()
    raise ApiError(422, "archive_rejected", str(exc)) from exc


def _store_version(
    db: Session,
    repo: LocalRepository,
    upload: UploadFile | None,
    number: int,
    upload_id: str | None = None,
) -> str | None:
    """Check and store the archive as version `number`. Returns the previous archive's key,
    which the caller deletes only after the new version is committed (FR3.19: the current
    version stays intact until the new one is accepted)."""
    if upload is None and not upload_id:
        raise ApiError(
            422, "validation_error", "Please correct the highlighted fields.",
            fields={"file": "Choose a .zip file."},
        )  # fmt: skip
    with tempfile.TemporaryDirectory(prefix="codeaudit-upload-") as tmp:
        assembled = False
        try:
            if upload is not None:
                path = _receive(upload, Path(tmp))
            else:
                path = _receive_parts(db, repo.user_id, upload_id, Path(tmp))
                assembled = True
            info = inspect_archive(path)
        except ArchiveRejected as exc:
            if assembled:  # a complete but rejected upload: its parts are of no further use
                raise UploadRejected(upload_prefix(repo.user_id, upload_id), str(exc)) from exc
            raise ApiError(422, "archive_rejected", str(exc)) from exc
        if upload_id:
            get_store(db).delete_prefix(upload_prefix(repo.user_id, upload_id))
        # The key is built from ids only, never from the uploaded file name.
        key = f"{local_repo_prefix(repo.user_id, repo.id)}v{number}.zip"
        get_store(db).put(key, path)
    previous = repo.archive_path
    repo.archive_path = key
    repo.latest_version = number
    db.add(
        RepositoryVersion(
            local_repository_id=repo.id,
            version_number=number,
            archive_size_bytes=info.archive_size_bytes,
            extracted_size_bytes=info.extracted_size_bytes,
            python_file_count=info.python_file_count,
        )
    )
    return previous if previous != key else None


def _drop_previous_archive(db: Session, key: str | None) -> None:
    """Only the latest archive is kept (FR3.20); removed once the new one is committed."""
    if key:
        get_store(db).delete_prefix(key)
        db.commit()


@router.get("", response_model=list[LocalRepositoryOut])
def list_repositories(user: User = Depends(current_user), db: Session = Depends(get_db)):
    repos = db.scalars(
        select(LocalRepository)
        .where(LocalRepository.user_id == user.id)
        .options(selectinload(LocalRepository.versions))
        .order_by(LocalRepository.created_at.desc())
    ).all()
    return [_out(db, r) for r in repos]


@router.post("", status_code=201, response_model=LocalRepositoryOut)
def upload_repository(
    name: str = Form(...),
    file: UploadFile | None = File(None),
    upload_id: str | None = Form(None),
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    """E3.20 to E3.22: validate, store and register as v1."""
    name = _check_name(name)
    if db.scalar(
        select(LocalRepository.id).where(
            LocalRepository.user_id == user.id, LocalRepository.name == name
        )
    ):
        raise NAME_TAKEN
    repo = LocalRepository(user_id=user.id, name=name, latest_version=1)
    db.add(repo)
    try:
        db.flush()
        _store_version(db, repo, file, 1, upload_id)
        db.commit()
    except IntegrityError as exc:  # the same name was taken a moment ago
        db.rollback()
        raise NAME_TAKEN from exc
    except UploadRejected as exc:
        _discard_parts(db, exc)
    except ApiError:
        db.rollback()
        raise
    return _out(db, _owned(db, user, repo.id))


@router.post("/{repo_id}/versions", status_code=201, response_model=LocalRepositoryOut)
def upload_version(
    repo_id: int,
    file: UploadFile | None = File(None),
    upload_id: str | None = Form(None),
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    """E3.23: add the next version and cancel unfinished fix work for the previous one."""
    repo = _owned(db, user, repo_id)
    # One new version at a time per repository, so two uploads can't take the same number.
    db.execute(select(LocalRepository.id).where(LocalRepository.id == repo.id).with_for_update())
    db.refresh(repo)
    try:
        previous = _store_version(db, repo, file, repo.latest_version + 1, upload_id)
    except UploadRejected as exc:
        _discard_parts(db, exc)
    cancel_unfinished_fix_work(db, repo)
    db.commit()
    _drop_previous_archive(db, previous)
    db.expire(repo)
    return _out(db, _owned(db, user, repo.id))


@router.delete("/{repo_id}", status_code=204)
def delete_repository(
    repo_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)
) -> None:
    """FR3.21: blocked while linked to a project (E3.26)."""
    repo = _owned(db, user, repo_id)
    if linked_project_name(db, repo):
        raise ApiError(409, "linked_to_project", "Delete the linked project first.")
    get_store(db).delete_prefix(local_repo_prefix(user.id, repo.id))
    db.delete(repo)
    db.commit()
