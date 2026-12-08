"""GitHub connections and local repositories with their versions (Modules 1 and 6).

Plain data returned by the persistence layer; no ORM state, no behaviour."""

from dataclasses import dataclass
from datetime import datetime


@dataclass(kw_only=True)
class GitHubConnection:
    id: int | None = None
    user_id: int | None = None
    installation_id: int | None = None
    account_login: str | None = None
    account_type: str | None = None
    status: str | None = None
    repository_count: int | None = None
    connected_at: datetime | None = None
    last_refreshed_at: datetime | None = None


@dataclass(kw_only=True)
class LocalRepository:
    id: int | None = None
    user_id: int | None = None
    name: str | None = None
    latest_version: int | None = None
    archive_path: str | None = None
    created_at: datetime | None = None


@dataclass(kw_only=True)
class RepositoryVersion:
    id: int | None = None
    local_repository_id: int | None = None
    version_number: int | None = None
    archive_size_bytes: int | None = None
    extracted_size_bytes: int | None = None
    python_file_count: int | None = None
    uploaded_at: datetime | None = None
