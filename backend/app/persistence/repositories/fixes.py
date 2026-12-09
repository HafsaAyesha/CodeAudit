"""Data access for fix suggestions and the LLM requests behind them (SDS 3.5.18, 3.5.19)."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import select

from app.business.entities import Finding, FixSuggestion, LLMRequest
from app.persistence.database import models as M
from app.persistence.database.unit_of_work import UnitOfWork, orm
from app.persistence.mappings import to_entities, to_entity
from app.persistence.repositories import base


def get(uow: UnitOfWork, suggestion_id: int) -> FixSuggestion | None:
    return base.get(uow, FixSuggestion, suggestion_id)


def get_fresh(uow: UnitOfWork, suggestion_id: int) -> FixSuggestion | None:
    """Read again from the database, ignoring anything cached in this unit of work. Pending
    changes are flushed first so they are not discarded."""
    uow.flush()
    orm(uow).expire_all()
    return base.get(uow, FixSuggestion, suggestion_id)


def add(uow: UnitOfWork, s: FixSuggestion) -> FixSuggestion:
    return base.add(uow, s)


def save(uow: UnitOfWork, s: FixSuggestion) -> FixSuggestion:
    return base.save(uow, s)


def for_scan_findings(
    uow: UnitOfWork, scan_id: int, finding_ids: list[UUID]
) -> list[FixSuggestion]:
    return to_entities(
        orm(uow).scalars(
            select(M.FixSuggestion).where(
                M.FixSuggestion.scan_id == scan_id, M.FixSuggestion.finding_id.in_(finding_ids)
            )
        )
    )


def by_ids(uow: UnitOfWork, project_id: int, ids: list[int]) -> list[FixSuggestion]:
    return to_entities(
        orm(uow).scalars(
            select(M.FixSuggestion).where(
                M.FixSuggestion.id.in_(ids), M.FixSuggestion.project_id == project_id
            )
        )
    )


def generating(uow: UnitOfWork, project_id: int) -> list[FixSuggestion]:
    return to_entities(
        orm(uow).scalars(
            select(M.FixSuggestion).where(
                M.FixSuggestion.project_id == project_id, M.FixSuggestion.status == "GENERATING"
            )
        )
    )


def any_generating(uow: UnitOfWork, project_ids: list[int]) -> bool:
    return (
        orm(uow).scalar(
            select(M.FixSuggestion.id)
            .where(
                M.FixSuggestion.project_id.in_(project_ids),
                M.FixSuggestion.status == "GENERATING",
            )
            .limit(1)
        )
        is not None
    )


def any_generating_since(uow: UnitOfWork, project_ids: list[int], cutoff: datetime) -> bool:
    return (
        orm(uow).scalar(
            select(M.FixSuggestion.id)
            .where(
                M.FixSuggestion.project_id.in_(project_ids),
                M.FixSuggestion.status == "GENERATING",
                M.FixSuggestion.updated_at >= cutoff,
            )
            .limit(1)
        )
        is not None
    )


def with_findings(
    uow: UnitOfWork, project_id: int, scan_id: int
) -> list[tuple[FixSuggestion, Finding]]:
    rows = (
        orm(uow)
        .execute(
            select(M.FixSuggestion, M.Finding)
            .join(M.Finding, M.Finding.id == M.FixSuggestion.finding_id)
            .where(M.FixSuggestion.project_id == project_id, M.FixSuggestion.scan_id == scan_id)
            .order_by(M.FixSuggestion.id)
        )
        .all()
    )
    return [(to_entity(s), to_entity(f)) for s, f in rows]


def approved_undelivered(uow: UnitOfWork, project_id: int, scan_id: int) -> list[FixSuggestion]:
    return to_entities(
        orm(uow).scalars(
            select(M.FixSuggestion)
            .where(
                M.FixSuggestion.project_id == project_id,
                M.FixSuggestion.scan_id == scan_id,
                M.FixSuggestion.approved.is_(True),
                M.FixSuggestion.delivery_id.is_(None),
                M.FixSuggestion.status == "READY",
            )
            .order_by(M.FixSuggestion.id)
        )
    )


def delivered_in(uow: UnitOfWork, delivery_id: int) -> list[FixSuggestion]:
    return to_entities(
        orm(uow).scalars(
            select(M.FixSuggestion)
            .where(M.FixSuggestion.delivery_id == delivery_id)
            .order_by(M.FixSuggestion.id)
        )
    )


def add_request(uow: UnitOfWork, request: LLMRequest) -> LLMRequest:
    return base.add(uow, request)
