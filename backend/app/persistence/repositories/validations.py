"""Data access for fix validations and their per-fix verdicts (SDS 3.5.20, 3.5.21)."""

from datetime import datetime

from sqlalchemy import select

from app.business.entities import Validation, ValidationFix
from app.business.enums import ACTIVE_VALIDATION_STATUSES
from app.persistence.database import models as M
from app.persistence.database.unit_of_work import UnitOfWork, orm
from app.persistence.mappings import maybe, to_entities
from app.persistence.repositories import base


def get(uow: UnitOfWork, validation_id: int) -> Validation | None:
    return base.get(uow, Validation, validation_id)


def add(uow: UnitOfWork, v: Validation, fix_ids: list[int]) -> Validation:
    base.add(uow, v)
    for fid in fix_ids:
        base.add(uow, ValidationFix(validation_id=v.id, fix_suggestion_id=fid, new_findings=[]))
    return v


def save(uow: UnitOfWork, v: Validation) -> Validation:
    return base.save(uow, v)


def fixes(uow: UnitOfWork, validation_id: int) -> list[ValidationFix]:
    return to_entities(
        orm(uow).scalars(
            select(M.ValidationFix)
            .where(M.ValidationFix.validation_id == validation_id)
            .order_by(M.ValidationFix.fix_suggestion_id)
        )
    )


def save_fix(uow: UnitOfWork, vf: ValidationFix) -> ValidationFix:
    return base.save(uow, vf)


def active(uow: UnitOfWork, project_id: int) -> Validation | None:
    return maybe(
        orm(uow).scalar(
            select(M.Validation)
            .where(
                M.Validation.project_id == project_id,
                M.Validation.status.in_(ACTIVE_VALIDATION_STATUSES),
            )
            .order_by(M.Validation.id.desc())
        )
    )


def all_active(uow: UnitOfWork, project_id: int) -> list[Validation]:
    return to_entities(
        orm(uow).scalars(
            select(M.Validation).where(
                M.Validation.project_id == project_id,
                M.Validation.status.in_(ACTIVE_VALIDATION_STATUSES),
            )
        )
    )


def stale_active(uow: UnitOfWork, project_id: int, queued_before: datetime) -> list[Validation]:
    return to_entities(
        orm(uow).scalars(
            select(M.Validation).where(
                M.Validation.project_id == project_id,
                M.Validation.status.in_(ACTIVE_VALIDATION_STATUSES),
                M.Validation.queued_at < queued_before,
            )
        )
    )


def latest(uow: UnitOfWork, project_id: int) -> Validation | None:
    return maybe(
        orm(uow).scalar(
            select(M.Validation)
            .where(M.Validation.project_id == project_id)
            .order_by(M.Validation.id.desc())
        )
    )


def latest_verdicts(uow: UnitOfWork, project_id: int) -> dict[int, str | None]:
    """Each fix's verdict in the newest validation that checked it."""
    verdicts: dict[int, str | None] = {}
    for fix_id, verdict in (
        orm(uow)
        .execute(
            select(M.ValidationFix.fix_suggestion_id, M.ValidationFix.verdict)
            .join(M.Validation, M.Validation.id == M.ValidationFix.validation_id)
            .where(M.Validation.project_id == project_id)
            .order_by(M.Validation.id.desc())
        )
        .all()
    ):
        verdicts.setdefault(fix_id, verdict)
    return verdicts
