"""Provider keys, fix suggestions, LLM requests, validations and deliveries (Modules 1 and 4).

Plain data returned by the persistence layer; no ORM state, no behaviour."""

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID


@dataclass(kw_only=True)
class ProviderKey:
    id: int | None = None
    user_id: int | None = None
    provider: str | None = None
    encrypted_key: bytes | None = None
    key_last_four: str | None = None
    status: str | None = None
    is_default: bool | None = None
    verified_at: datetime | None = None
    status_reason: str | None = None


@dataclass(kw_only=True)
class FixSuggestion:
    id: int | None = None
    project_id: int | None = None
    finding_id: UUID | None = None
    scan_id: int | None = None
    provider: str | None = None
    model: str | None = None
    status: str | None = None
    diff: str | None = None
    edit: dict | None = None
    explanation: str | None = None
    failure_reason: str | None = None
    failure_kind: str | None = None
    approved: bool | None = None
    delivery_id: int | None = None
    generation: int | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None


@dataclass(kw_only=True)
class LLMRequest:
    id: int | None = None
    fix_suggestion_id: int | None = None
    provider: str | None = None
    model: str | None = None
    attempt: int | None = None
    tokens_sent: int | None = None
    tokens_received: int | None = None
    response_time_ms: int | None = None
    outcome: str | None = None
    error_message: str | None = None
    created_at: datetime | None = None


@dataclass(kw_only=True)
class Validation:
    id: int | None = None
    project_id: int | None = None
    scan_id: int | None = None
    status: str | None = None
    current_stage: str | None = None
    failure_reason: str | None = None
    queued_at: datetime | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None


@dataclass(kw_only=True)
class ValidationFix:
    validation_id: int | None = None
    fix_suggestion_id: int | None = None
    verdict: str | None = None
    verdict_reason: str | None = None
    target_resolved: bool | None = None
    new_findings: list | None = None


@dataclass(kw_only=True)
class Delivery:
    id: int | None = None
    project_id: int | None = None
    type: str | None = None
    branch_name: str | None = None
    pr_title: str | None = None
    pr_number: int | None = None
    pr_url: str | None = None
    patch: str | None = None
    created_at: datetime | None = None
