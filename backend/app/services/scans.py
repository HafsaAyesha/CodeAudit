"""Creating and querying scans (FR6.9 to FR6.14, FR7, FR12.1)."""

from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.analysis.orchestrator import architecture_of
from app.analysis.registry import availability, get_analyser
from app.analysis.rules import SEVERITIES
from app.core.config import get_settings
from app.core.errors import ApiError
from app.models import AnalyserRun, Finding, Project, Scan
from app.models.scan import ACTIVE_SCAN_STATUSES

# Tests replace this to run the job inline instead of through Redis.
_enqueue = None


def enqueue(scan_id: int) -> None:
    if _enqueue is not None:
        _enqueue(scan_id)
        return
    from app.worker.tasks import run_scan_task

    run_scan_task.delay(scan_id)


def _expire_stale(db: Session, project_id: int) -> None:
    """A scan whose worker died stays RUNNING forever; fail it once well past the limit."""
    limit = get_settings().scan_time_limit_seconds + 10 * 60
    cutoff = datetime.now(UTC) - timedelta(seconds=limit)
    stale = db.scalars(
        select(Scan).where(
            Scan.project_id == project_id,
            Scan.status.in_(ACTIVE_SCAN_STATUSES),
            Scan.queued_at < cutoff,
        )
    ).all()
    for scan in stale:
        scan.status = "FAILED"
        scan.failure_reason = "The scan stopped responding and was cancelled."
        scan.finished_at = datetime.now(UTC)
    if stale:
        db.commit()


def active_scan(db: Session, project_id: int) -> Scan | None:
    _expire_stale(db, project_id)
    return db.scalar(
        select(Scan)
        .where(Scan.project_id == project_id, Scan.status.in_(ACTIVE_SCAN_STATUSES))
        .order_by(Scan.id.desc())
    )


def source_context(project: Project) -> str:
    if project.source_type == "LOCAL":
        return f"local:{project.local_repository_id}"
    return f"branch:{project.branch}"


def create_full_scan(db: Session, project: Project, analysers: list[str]) -> Scan:
    # Lock the project row so two requests cannot both start a scan (one active scan).
    db.execute(select(Project.id).where(Project.id == project.id).with_for_update())
    if active_scan(db, project.id):
        raise ApiError(409, "scan_running", "A scan is already running for this project.")
    config = project.configuration
    available = availability()
    if not analysers:
        raise ApiError(422, "validation_error", "Select at least one analysis module.")
    for a in analysers:
        if a not in config.enabled_analysers:
            raise ApiError(422, "validation_error", f"{a} is not enabled for this project.")
        if not available.get(a, (False, None))[0]:
            raise ApiError(422, "validation_error", f"{a} is not available on this server.")
    number = (
        db.scalar(select(func.max(Scan.scan_number)).where(Scan.project_id == project.id)) or 0
    ) + 1
    from app.analysis.rules import ANALYSERS

    ordered = [a for a in ANALYSERS if a in analysers]
    scan = Scan(
        project_id=project.id,
        scan_number=number,
        scan_type="FULL",
        source_context=source_context(project),
        selected_analysers=ordered,
        config_snapshot={
            "rule_settings": config.rule_settings,
            "thresholds": config.thresholds,
            "exclusions": config.exclusions,
            "architecture": architecture_of(db, project),
            "analyser_versions": {a: get_analyser(a).version for a in ordered},
            "ml_model_version": None,
        },
        status="QUEUED",
        warnings=[],
    )
    scan.analyser_runs = [AnalyserRun(analyser=a, status="NOT_RUN") for a in ordered]
    db.add(scan)
    db.commit()
    return scan


def open_counts(db: Session, project_id: int, source: str | None = None) -> dict[str, int]:
    stmt = (
        select(Finding.severity, func.count())
        .where(Finding.project_id == project_id, Finding.status == "OPEN")
        .group_by(Finding.severity)
    )
    if source is not None:
        stmt = stmt.where(Finding.source_context == source)
    counts = dict(db.execute(stmt).all())
    return {s: counts.get(s, 0) for s in SEVERITIES}


def latest_scan(db: Session, project_id: int) -> Scan | None:
    return db.scalar(select(Scan).where(Scan.project_id == project_id).order_by(Scan.id.desc()))
