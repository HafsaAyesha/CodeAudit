"""Uploads in parts (MK3.3). HTTP only: the rules are in business.services.repositories.uploads."""

from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from app.business.services.repositories import uploads
from app.persistence.database.models import User
from app.persistence.database.session import get_db
from app.presentation.api.schemas.local_repositories import UploadIn, UploadOut
from app.presentation.dependencies.auth import current_user

router = APIRouter(prefix="/uploads", tags=["local repositories"])


@router.post("", status_code=201, response_model=UploadOut)
def start_upload(
    body: UploadIn, user: User = Depends(current_user), db: Session = Depends(get_db)
) -> UploadOut:
    upload_id = uploads.start_upload(db, user, body.filename, body.size_bytes)
    return UploadOut(upload_id=upload_id, part_bytes=uploads.PART_BYTES)


@router.put("/{upload_id}/parts/{number}", status_code=204)
async def put_part(
    upload_id: str,
    number: int,
    request: Request,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
) -> None:
    uploads.check_upload_id(upload_id)  # before reading the body
    uploads.put_part(db, user, upload_id, number, await request.body())
