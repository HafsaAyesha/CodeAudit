"""Projects, their configuration and architecture layers (Modules 2 and 11).

Plain data returned by the persistence layer; no ORM state, no behaviour."""

from dataclasses import dataclass
from datetime import datetime


@dataclass(kw_only=True)
class Project:
    id: int | None = None
    user_id: int | None = None
    name: str | None = None
    source_type: str | None = None
    github_repo_id: int | None = None
    github_repo_full_name: str | None = None
    branch: str | None = None
    local_repository_id: int | None = None
    index_path: str | None = None
    index_revision: str | None = None
    index_exclusions_hash: str | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None


@dataclass(kw_only=True)
class ProjectConfiguration:
    project_id: int | None = None
    enabled_analysers: list | None = None
    rule_settings: dict | None = None
    thresholds: dict | None = None
    exclusions: list | None = None
    pr_comments_enabled: bool | None = None
    updated_at: datetime | None = None


@dataclass(kw_only=True)
class ArchitectureLayer:
    id: int | None = None
    project_id: int | None = None
    name: str | None = None
    description: str | None = None
    paths: list | None = None


@dataclass(kw_only=True)
class LayerDependency:
    from_layer_id: int | None = None
    to_layer_id: int | None = None
