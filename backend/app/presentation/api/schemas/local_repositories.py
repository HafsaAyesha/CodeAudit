"""Request and response bodies for local repositories and uploads (MK3.3)."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict

from app.business.services.repositories.local_repositories import RepositoryDetail


class UploadIn(BaseModel):
    filename: str
    size_bytes: int


class UploadOut(BaseModel):
    upload_id: str
    part_bytes: int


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

    @classmethod
    def from_detail(cls, detail: RepositoryDetail) -> "LocalRepositoryOut":
        repo = detail.repo
        versions = [
            VersionOut.model_validate(v).model_copy(
                update={"scan_numbers": detail.scan_numbers.get(v.version_number, [])}
            )
            for v in detail.versions
        ]
        return cls(
            id=repo.id,
            name=repo.name,
            latest_version=repo.latest_version,
            created_at=repo.created_at,
            linked_project=detail.linked_project,
            current=versions[0],
            versions=versions,
        )
