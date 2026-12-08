"""Request and response bodies for projects and project settings."""

import re
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from app.business.rules.catalogue import ANALYSERS, DOCSTRING_TARGETS, RULES_BY_ID, SEVERITIES

Analyser = Literal["STATIC", "ML", "ARCHITECTURE", "SE_STANDARDS"]
Severity = Literal["CRITICAL", "HIGH", "MEDIUM", "LOW"]


def _project_name(value: str) -> str:
    value = value.strip()
    if not value:
        raise ValueError("Project name is required.")
    if len(value) > 100:
        raise ValueError("Project name must be at most 100 characters.")
    return value


class ProjectCreateIn(BaseModel):
    name: str
    source_type: Literal["GITHUB", "LOCAL"]
    github_repo_full_name: str | None = None
    branch: str | None = None
    local_repository_id: int | None = None

    _name = field_validator("name")(_project_name)

    @model_validator(mode="after")
    def _source(self) -> "ProjectCreateIn":
        if self.source_type == "GITHUB":
            if not self.github_repo_full_name or not self.branch:
                raise ValueError("Choose a repository and a branch.")
            if not re.fullmatch(r"[\w.-]+/[\w.-]+", self.github_repo_full_name):
                raise ValueError("Choose a repository and a branch.")
        elif not self.local_repository_id:
            raise ValueError("Choose a local repository.")
        return self


class ProjectUpdateIn(BaseModel):
    name: str
    branch: str | None = None

    _name = field_validator("name")(_project_name)


class SeverityCounts(BaseModel):
    CRITICAL: int = 0
    HIGH: int = 0
    MEDIUM: int = 0
    LOW: int = 0


class LastScanOut(BaseModel):
    scan_number: int
    status: str
    finished_at: datetime | None
    queued_at: datetime


class ProjectOut(BaseModel):
    id: int
    name: str
    source_type: str
    github_repo_full_name: str | None
    branch: str | None
    local_repository_id: int | None
    local_repository_name: str | None
    local_version: int | None
    local_uploaded_at: datetime | None
    created_at: datetime
    updated_at: datetime
    last_scan: LastScanOut | None = None
    open_findings: SeverityCounts = SeverityCounts()
    has_active_work: bool = False


class LayerIn(BaseModel):
    name: str = Field(max_length=100)
    description: str | None = Field(default=None, max_length=500)
    paths: list[str]

    @field_validator("name")
    @classmethod
    def _name(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("Layer name is required.")
        return v

    @field_validator("paths")
    @classmethod
    def _paths(cls, v: list[str]) -> list[str]:
        cleaned = []
        for p in v:
            p = p.strip().strip("/")
            if not p or p.startswith("..") or "/../" in f"/{p}/" or "\\" in p:
                raise ValueError(f"Invalid path: {p!r}")
            cleaned.append(p)
        return cleaned


class ArchitectureIn(BaseModel):
    layers: list[LayerIn] = Field(max_length=50)
    # Allowed import directions as [from_layer_name, to_layer_name] pairs.
    allowed: list[tuple[str, str]] = []


class RuleSetting(BaseModel):
    enabled: bool = True
    severity_override: Severity | None = None


class RulesIn(BaseModel):
    enabled_analysers: list[Analyser]
    rule_settings: dict[str, RuleSetting]

    @field_validator("enabled_analysers")
    @classmethod
    def _at_least_one(cls, v: list[str]) -> list[str]:
        if not v:
            raise ValueError("At least one analyser must be enabled.")
        return [a for a in ANALYSERS if a in v]

    @field_validator("rule_settings")
    @classmethod
    def _known(cls, v: dict[str, RuleSetting]) -> dict[str, RuleSetting]:
        unknown = [k for k in v if k not in RULES_BY_ID]
        if unknown:
            raise ValueError(f"Unknown rule: {unknown[0]}")
        return v


class ThresholdsIn(BaseModel):
    max_function_lines: int = Field(gt=0, le=100000)
    max_class_lines: int = Field(gt=0, le=100000)
    max_module_lines: int = Field(gt=0, le=1000000)
    max_nesting: int = Field(gt=0, le=100)
    max_complexity: int = Field(gt=0, le=1000)
    min_duplicate_lines: int = Field(gt=0, le=10000)
    docstrings_required: list[Literal["MODULE", "CLASS", "PUBLIC_FUNCTION", "METHOD"]]

    @field_validator("docstrings_required")
    @classmethod
    def _ordered(cls, v: list[str]) -> list[str]:
        return [t for t in DOCSTRING_TARGETS if t in v]


class ExclusionsIn(BaseModel):
    exclusions: list[str] = Field(max_length=200)
    pr_comments_enabled: bool

    @field_validator("exclusions")
    @classmethod
    def _clean(cls, v: list[str]) -> list[str]:
        seen: list[str] = []
        for item in v:
            item = item.strip()
            if not item:
                raise ValueError("Enter a path or glob pattern.")
            if len(item) > 300:
                raise ValueError("Exclusions must be at most 300 characters.")
            if item in seen:
                raise ValueError(f"{item} is already excluded.")
            seen.append(item)
        return seen


class LayerOut(BaseModel):
    id: int
    name: str
    description: str | None
    paths: list[str]


class SettingsOut(BaseModel):
    architecture: dict  # {"layers": [LayerOut], "allowed": [[from, to]]}
    enabled_analysers: list[str]
    rule_settings: dict[str, dict]
    thresholds: dict
    exclusions: list[str]
    pr_comments_enabled: bool
    updated_at: datetime


__all__ = ["SEVERITIES"]
