"""Uploads in parts, for hosts that limit request bodies (Vercel Functions: 4.5 MB).

The browser starts an upload, sends the ZIP in parts of at most ``PART_BYTES`` and then names
the upload instead of attaching a file when it creates a repository or a version. The parts
are joined, checked and stored exactly like a single-request upload (FR3.17). Each user has
at most one unfinished upload: starting another discards the previous one's parts.
"""

import secrets
import tempfile
from pathlib import Path

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.api.deps import current_user
from app.core.config import get_settings
from app.core.db import get_db
from app.core.errors import ApiError
from app.models import User
from app.services.storage import get_store, upload_prefix, user_uploads_prefix

router = APIRouter(prefix="/uploads", tags=["local repositories"])

PART_BYTES = 4 * 1024 * 1024
MAX_PARTS = 100_000
_ID_CHARS = set("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_")


class UploadIn(BaseModel):
    filename: str
    size_bytes: int


class UploadOut(BaseModel):
    upload_id: str
    part_bytes: int


def check_upload_id(upload_id: str) -> str:
    if not upload_id or len(upload_id) > 64 or not set(upload_id) <= _ID_CHARS:
        raise ApiError(404, "not_found", "Upload not found.")
    return upload_id


@router.post("", status_code=201, response_model=UploadOut)
def start_upload(
    body: UploadIn, user: User = Depends(current_user), db: Session = Depends(get_db)
) -> UploadOut:
    if not body.filename.lower().endswith(".zip"):
        raise ApiError(422, "archive_rejected", "Only .zip files are accepted.")
    if body.size_bytes > get_settings().upload_max_bytes:
        raise ApiError(422, "archive_rejected", "This archive is larger than 50 MB.")
    store = get_store(db)
    store.delete_prefix(user_uploads_prefix(user.id))
    db.commit()
    return UploadOut(upload_id=secrets.token_urlsafe(16), part_bytes=PART_BYTES)


@router.put("/{upload_id}/parts/{number}", status_code=204)
async def put_part(
    upload_id: str,
    number: int,
    request: Request,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
) -> None:
    check_upload_id(upload_id)
    if not 0 <= number < MAX_PARTS:
        raise ApiError(422, "validation_error", "Too many parts.")
    data = await request.body()
    if len(data) > PART_BYTES:
        raise ApiError(422, "validation_error", "Each part must be at most 4 MB.")
    store = get_store(db)
    prefix = upload_prefix(user.id, upload_id)
    key = f"{prefix}part-{number:05d}"
    # Stop storing as soon as the parts together pass the limit (a re-sent part replaces
    # the earlier copy, so its old size is not counted twice). The limit covers all of the
    # user's pending parts, so new upload IDs can't be used to store more.
    pending = user_uploads_prefix(user.id)
    existing = store.total_size(key)
    if store.total_size(pending) - existing + len(data) > get_settings().upload_max_bytes:
        store.delete_prefix(pending)
        db.commit()
        raise ApiError(422, "archive_rejected", "This archive is larger than 50 MB.")
    with tempfile.TemporaryDirectory(prefix="codeaudit-part-") as tmp:
        path = Path(tmp) / "part"
        path.write_bytes(data)
        store.put(key, path)
    db.commit()


def assemble(db: Session, user_id: int, upload_id: str, dest: Path, max_bytes: int) -> Path:
    """Join an upload's parts into ``dest``; raises ValueError past the size limit and
    LookupError when the upload has no parts."""
    store = get_store(db)
    prefix = upload_prefix(user_id, check_upload_id(upload_id))
    keys = store.keys(prefix)
    if not keys:
        raise LookupError(upload_id)
    numbers = [int(k.rsplit("-", 1)[1]) for k in keys]
    if numbers != list(range(len(numbers))):
        raise LookupError(upload_id)  # a part is missing
    size = 0
    with open(dest, "wb") as out, tempfile.TemporaryDirectory(prefix="codeaudit-part-") as tmp:
        part = Path(tmp) / "part"
        for key in keys:
            store.get_to(key, part)
            data = part.read_bytes()
            size += len(data)
            if size > max_bytes:
                raise ValueError("too large")
            out.write(data)
    return dest
