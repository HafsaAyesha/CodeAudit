"""Local repository uploads and versions (MK3.3, FR3.16 to FR3.21, FR10.1, FR10.2).

HTTP only: the rules are in app.business.services.repositories.local_repositories.
"""

from fastapi import APIRouter, Depends, File, Form, UploadFile
from sqlalchemy.orm import Session

from app.business.services.repositories import local_repositories as service
from app.business.services.repositories.local_repositories import IncomingFile
from app.persistence.database.models import User
from app.persistence.database.session import get_db
from app.presentation.api.schemas.local_repositories import LocalRepositoryOut
from app.presentation.dependencies.auth import current_user

router = APIRouter(prefix="/local-repositories", tags=["local repositories"])


def _incoming(file: UploadFile | None) -> IncomingFile | None:
    return IncomingFile(file.filename, file.file) if file is not None else None


@router.get("", response_model=list[LocalRepositoryOut])
def list_repositories(user: User = Depends(current_user), db: Session = Depends(get_db)):
    return [LocalRepositoryOut.from_detail(d) for d in service.list_for_user(db, user)]


@router.post("", status_code=201, response_model=LocalRepositoryOut)
def upload_repository(
    name: str = Form(...),
    file: UploadFile | None = File(None),
    upload_id: str | None = Form(None),
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    """E3.20 to E3.22."""
    detail = service.create(db, user, name, _incoming(file), upload_id)
    return LocalRepositoryOut.from_detail(detail)


@router.post("/{repo_id}/versions", status_code=201, response_model=LocalRepositoryOut)
def upload_version(
    repo_id: int,
    file: UploadFile | None = File(None),
    upload_id: str | None = Form(None),
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    """E3.23."""
    detail = service.add_version(db, user, repo_id, _incoming(file), upload_id)
    return LocalRepositoryOut.from_detail(detail)


@router.delete("/{repo_id}", status_code=204)
def delete_repository(
    repo_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)
) -> None:
    """FR3.21, E3.25, E3.26."""
    service.delete(db, user, repo_id)
