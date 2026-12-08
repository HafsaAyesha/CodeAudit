"""Uploads in parts (MK3.3). HTTP only: the rules are in app.services.uploads."""

from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from app.api.deps import current_user
from app.core.db import get_db
from app.models import User
from app.schemas.local_repositories import UploadIn, UploadOut
from app.services import uploads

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
