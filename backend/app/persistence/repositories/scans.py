"""Data access for scans, analyser runs and coverage (SDS 3.5.12 to 3.5.14)."""

from datetime import datetime

from sqlalchemy import func, select, update

from app.business.entities import AnalyserRun, Scan, ScanAnalyserCoverage
from app.business.enums import ACTIVE_SCAN_STATUSES
from app.persistence.database import models as M
from app.persistence.database.unit_of_work import UnitOfWork, orm
from app.persistence.mappings import maybe, to_entities
from app.persistence.repositories import base


def get(uow: UnitOfWork, scan_id: int) -> Scan | None:
    return base.get(uow, Scan, scan_id)


def by_number(uow: UnitOfWork, project_id: int, scan_number: int) -> Scan | None:
    return maybe(
        orm(uow).scalar(
            select(M.Scan).where(M.Scan.project_id == project_id, M.Scan.scan_number == scan_number)
        )
    )


def add(uow: UnitOfWork, scan: Scan, analysers: list[str]) -> Scan:
    base.add(uow, scan)
    for a in analysers:
        base.add(uow, AnalyserRun(scan_id=scan.id, analyser=a, status="NOT_RUN"))
    return scan


def claim(uow: UnitOfWork, scan_id: int, started_at: datetime) -> bool:
    """QUEUED -> RUNNING in one statement, so only one runner ever starts a scan."""
    result = orm(uow).execute(
        update(M.Scan)
        .where(M.Scan.id == scan_id, M.Scan.status == "QUEUED")
        .values(status="RUNNING", started_at=started_at)
        .execution_options(synchronize_session=False)
    )
    return result.rowcount == 1


def save(uow: UnitOfWork, scan: Scan) -> Scan:
    return base.save(uow, scan)


def stale_active(uow: UnitOfWork, project_id: int, queued_before: datetime) -> list[Scan]:
    return to_entities(
        orm(uow).scalars(
            select(M.Scan).where(
                M.Scan.project_id == project_id,
                M.Scan.status.in_(ACTIVE_SCAN_STATUSES),
                M.Scan.queued_at < queued_before,
            )
        )
    )


def active(uow: UnitOfWork, project_id: int) -> Scan | None:
    return maybe(
        orm(uow).scalar(
            select(M.Scan)
            .where(M.Scan.project_id == project_id, M.Scan.status.in_(ACTIVE_SCAN_STATUSES))
            .order_by(M.Scan.id.desc())
        )
    )


def latest(uow: UnitOfWork, project_id: int) -> Scan | None:
    return maybe(
        orm(uow).scalar(
            select(M.Scan).where(M.Scan.project_id == project_id).order_by(M.Scan.id.desc())
        )
    )


def next_number(uow: UnitOfWork, project_id: int) -> int:
    current = orm(uow).scalar(
        select(func.max(M.Scan.scan_number)).where(M.Scan.project_id == project_id)
    )
    return (current or 0) + 1


def history(
    uow: UnitOfWork,
    project_id: int,
    status: str | None = None,
    scan_type: str | None = None,
) -> list[Scan]:
    stmt = select(M.Scan).where(M.Scan.project_id == project_id).order_by(M.Scan.scan_number.desc())
    if status:
        stmt = stmt.where(M.Scan.status == status)
    if scan_type:
        stmt = stmt.where(M.Scan.scan_type == scan_type)
    return to_entities(orm(uow).scalars(stmt))


def runs(uow: UnitOfWork, scan_id: int) -> list[AnalyserRun]:
    return to_entities(
        orm(uow).scalars(
            select(M.AnalyserRun).where(M.AnalyserRun.scan_id == scan_id).order_by(M.AnalyserRun.id)
        )
    )


def runs_for(uow: UnitOfWork, scan_ids: list[int]) -> dict[int, list[AnalyserRun]]:
    out: dict[int, list[AnalyserRun]] = {i: [] for i in scan_ids}
    if scan_ids:
        rows = orm(uow).scalars(
            select(M.AnalyserRun)
            .where(M.AnalyserRun.scan_id.in_(scan_ids))
            .order_by(M.AnalyserRun.id)
        )
        for run in to_entities(rows):
            out[run.scan_id].append(run)
    return out


def save_run(uow: UnitOfWork, run: AnalyserRun) -> AnalyserRun:
    return base.save(uow, run)


def coverage(uow: UnitOfWork, scan_id: int) -> list[ScanAnalyserCoverage]:
    return to_entities(
        orm(uow).scalars(
            select(M.ScanAnalyserCoverage).where(M.ScanAnalyserCoverage.scan_id == scan_id)
        )
    )


def add_coverage(uow: UnitOfWork, rows: list[ScanAnalyserCoverage]) -> None:
    session = orm(uow)
    for c in rows:
        session.add(
            M.ScanAnalyserCoverage(
                scan_id=c.scan_id,
                analyser=c.analyser,
                file_path=c.file_path,
                coverage_status=c.coverage_status,
                rule_config_hash=c.rule_config_hash,
                threshold_config_hash=c.threshold_config_hash,
            )
        )
    session.flush()
