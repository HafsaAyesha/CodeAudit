"""Data access for findings, their per-scan reports and PR comments (SDS 3.5.15 to 3.5.17)."""

from uuid import UUID

from sqlalchemy import func, select

from app.business.entities import Finding, PrComment, Scan, ScanFinding
from app.persistence.database import models as M
from app.persistence.database.unit_of_work import UnitOfWork, orm
from app.persistence.mappings import maybe, to_entities, to_entity
from app.persistence.repositories import base

COMPLETED = ("COMPLETED", "COMPLETED_WITH_WARNINGS")


def get(uow: UnitOfWork, finding_id: UUID) -> Finding | None:
    return base.get(uow, Finding, finding_id)


def owned(uow: UnitOfWork, project_id: int, finding_id: UUID) -> Finding | None:
    return maybe(
        orm(uow).scalar(
            select(M.Finding).where(M.Finding.id == finding_id, M.Finding.project_id == project_id)
        )
    )


def by_ids(uow: UnitOfWork, project_id: int, ids: list[UUID]) -> list[Finding]:
    return to_entities(
        orm(uow).scalars(
            select(M.Finding).where(M.Finding.project_id == project_id, M.Finding.id.in_(ids))
        )
    )


def in_scan(uow: UnitOfWork, project_id: int, scan_id: int, ids: list[UUID]) -> list[Finding]:
    """Those of the given findings that the scan reported."""
    return to_entities(
        orm(uow).scalars(
            select(M.Finding)
            .join(M.ScanFinding, M.ScanFinding.finding_id == M.Finding.id)
            .where(
                M.Finding.id.in_(ids),
                M.Finding.project_id == project_id,
                M.ScanFinding.scan_id == scan_id,
            )
        )
    )


def for_context(uow: UnitOfWork, project_id: int, source_context: str) -> list[Finding]:
    return to_entities(
        orm(uow).scalars(
            select(M.Finding).where(
                M.Finding.project_id == project_id, M.Finding.source_context == source_context
            )
        )
    )


def add(uow: UnitOfWork, finding: Finding) -> Finding:
    return base.add(uow, finding)


def save(uow: UnitOfWork, finding: Finding) -> Finding:
    return base.save(uow, finding)


def add_scan_finding(uow: UnitOfWork, sf: ScanFinding) -> None:
    orm(uow).add(
        M.ScanFinding(
            scan_id=sf.scan_id, finding_id=sf.finding_id, severity=sf.severity, evidence=sf.evidence
        )
    )


def scan_finding(uow: UnitOfWork, scan_id: int, finding_id: UUID) -> ScanFinding | None:
    return maybe(orm(uow).get(M.ScanFinding, (scan_id, finding_id)))


def reported_by(uow: UnitOfWork, scan_id: int) -> list[tuple[Finding, str, dict]]:
    """(finding, severity, evidence) for each finding the scan reported."""
    rows = (
        orm(uow)
        .execute(
            select(M.Finding, M.ScanFinding.severity, M.ScanFinding.evidence)
            .join(M.ScanFinding, M.ScanFinding.finding_id == M.Finding.id)
            .where(M.ScanFinding.scan_id == scan_id)
        )
        .all()
    )
    return [(to_entity(f), sev, ev) for f, sev, ev in rows]


def fixed_in(uow: UnitOfWork, scan_id: int) -> list[Finding]:
    return to_entities(
        orm(uow).scalars(select(M.Finding).where(M.Finding.fixed_in_scan_id == scan_id))
    )


def open_counts_by_severity(
    uow: UnitOfWork, project_id: int, source_context: str | None = None
) -> dict[str, int]:
    stmt = (
        select(M.Finding.severity, func.count())
        .where(M.Finding.project_id == project_id, M.Finding.status == "OPEN")
        .group_by(M.Finding.severity)
    )
    if source_context is not None:
        stmt = stmt.where(M.Finding.source_context == source_context)
    return dict(orm(uow).execute(stmt).all())


def open_counts_by_analyser(
    uow: UnitOfWork, project_id: int, source_context: str
) -> dict[str, int]:
    names = (
        select(func.unnest(M.Finding.analysers).label("analyser"))
        .where(
            M.Finding.project_id == project_id,
            M.Finding.status == "OPEN",
            M.Finding.source_context == source_context,
        )
        .subquery()
    )
    return dict(
        orm(uow).execute(select(names.c.analyser, func.count()).group_by(names.c.analyser)).all()
    )


def completed_scans(uow: UnitOfWork, project_id: int) -> list[Scan]:
    return to_entities(
        orm(uow).scalars(
            select(M.Scan)
            .where(M.Scan.project_id == project_id, M.Scan.status.in_(COMPLETED))
            .order_by(M.Scan.scan_number.desc())
        )
    )


def completed_scan(uow: UnitOfWork, project_id: int, scan_number: int | None) -> Scan | None:
    """The given completed scan, or the latest completed one."""
    stmt = select(M.Scan).where(M.Scan.project_id == project_id, M.Scan.status.in_(COMPLETED))
    if scan_number is not None:
        stmt = stmt.where(M.Scan.scan_number == scan_number)
    return maybe(orm(uow).scalar(stmt.order_by(M.Scan.scan_number.desc())))


def recent_scans(uow: UnitOfWork, project_id: int, limit: int) -> list[Scan]:
    return to_entities(
        orm(uow).scalars(
            select(M.Scan)
            .where(M.Scan.project_id == project_id)
            .order_by(M.Scan.scan_number.desc())
            .limit(limit)
        )
    )


def scan_numbers(uow: UnitOfWork, ids: set[int]) -> dict[int, int]:
    if not ids:
        return {}
    return dict(
        orm(uow).execute(select(M.Scan.id, M.Scan.scan_number).where(M.Scan.id.in_(ids))).all()
    )


def posted_pr_comments(uow: UnitOfWork, project_id: int, pr_number: int) -> set[UUID]:
    return set(
        orm(uow).scalars(
            select(M.PrComment.finding_id).where(
                M.PrComment.project_id == project_id, M.PrComment.pr_number == pr_number
            )
        )
    )


def add_pr_comment(uow: UnitOfWork, comment: PrComment) -> None:
    base.add(uow, comment)
