"""Findings of a scan: listing, filtering, sorting and status changes (FR8.1 to FR8.7, FR8.12
to FR8.14), plus the dashboard summary (FR6.2 to FR6.6)."""

from dataclasses import dataclass, field
from decimal import Decimal
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.business.exceptions import BusinessError, ErrorKind
from app.business.rules.catalogue import ANALYSERS, RULES_BY_ID, SEVERITIES
from app.business.services.scans import scans as scan_service
from app.persistence.database.models import Finding, Project, Scan, ScanFinding

COMPLETED = ("COMPLETED", "COMPLETED_WITH_WARNINGS")
STATUSES = ("OPEN", "IGNORED", "FIXED")
SEVERITY_RANK = {s: i for i, s in enumerate(SEVERITIES)}  # CRITICAL = 0
SORT_KEYS = ("severity", "category", "rule", "file", "source", "status", "confidence")


@dataclass
class Filters:
    severity: list[str] = field(default_factory=list)
    category: list[str] = field(default_factory=list)
    file: str | None = None
    analyser: list[str] = field(default_factory=list)
    status: list[str] = field(default_factory=list)
    sort: str = "severity"
    order: str = "asc"  # for severity, asc means Critical first

    def is_empty(self) -> bool:
        return not (self.severity or self.category or self.file or self.analyser or self.status)


@dataclass
class Row:
    finding: Finding
    severity: str  # as reported in the selected scan
    evidence: dict
    reported: bool  # reported by the selected scan (False: fixed in it)


def completed_scans(db: Session, project_id: int) -> list[Scan]:
    return list(
        db.scalars(
            select(Scan)
            .where(Scan.project_id == project_id, Scan.status.in_(COMPLETED))
            .order_by(Scan.scan_number.desc())
        ).all()
    )


def resolve_scan(db: Session, project: Project, scan_number: int | None) -> Scan:
    stmt = select(Scan).where(Scan.project_id == project.id, Scan.status.in_(COMPLETED))
    if scan_number is not None:
        stmt = stmt.where(Scan.scan_number == scan_number)
    scan = db.scalar(stmt.order_by(Scan.scan_number.desc()))
    if scan is None:
        if scan_number is None:
            raise BusinessError(ErrorKind.NOT_FOUND, "no_completed_scan", "No completed scan yet.")
        raise BusinessError(ErrorKind.NOT_FOUND, "not_found", "Scan not found or not completed.")
    return scan


def scan_rows(db: Session, scan: Scan) -> list[Row]:
    """Findings the scan reported, plus those it marked Fixed."""
    reported = db.execute(
        select(Finding, ScanFinding.severity, ScanFinding.evidence)
        .join(ScanFinding, ScanFinding.finding_id == Finding.id)
        .where(ScanFinding.scan_id == scan.id)
    ).all()
    rows = [Row(f, sev, ev, True) for f, sev, ev in reported]
    fixed = db.scalars(select(Finding).where(Finding.fixed_in_scan_id == scan.id)).all()
    rows.extend(Row(f, f.severity, f.evidence, False) for f in fixed)
    return rows


def apply_filters(rows: list[Row], filters: Filters) -> list[Row]:
    out = []
    file = (filters.file or "").strip().strip("/")
    for r in rows:
        f = r.finding
        if filters.severity and r.severity not in filters.severity:
            continue
        if filters.category and f.category not in filters.category:
            continue
        if file and not (f.file_path == file or f.file_path.startswith(file + "/")):
            continue
        if filters.analyser and not set(f.analysers) & set(filters.analyser):
            continue
        if filters.status and f.status not in filters.status:
            continue
        out.append(r)
    key = {
        "severity": lambda r: (SEVERITY_RANK.get(r.severity, 9), r.finding.file_path),
        "category": lambda r: (r.finding.category, SEVERITY_RANK.get(r.severity, 9)),
        "rule": lambda r: (r.finding.rule_id, r.finding.file_path),
        "file": lambda r: (r.finding.file_path, r.finding.line_start or 0),
        "source": lambda r: (ANALYSERS.index(r.finding.analysers[0]), r.finding.file_path),
        "status": lambda r: (STATUSES.index(r.finding.status), SEVERITY_RANK.get(r.severity, 9)),
        "confidence": lambda r: (
            float(r.finding.confidence if r.finding.confidence is not None else Decimal(-1)),
            SEVERITY_RANK.get(r.severity, 9),
        ),
    }.get(filters.sort)
    if key is None:
        raise BusinessError(
            ErrorKind.INVALID, "validation_error", f"Cannot sort by {filters.sort}."
        )
    out.sort(key=key, reverse=filters.order == "desc")
    return out


def scan_numbers(db: Session, ids: set[int]) -> dict[int, int]:
    if not ids:
        return {}
    return dict(db.execute(select(Scan.id, Scan.scan_number).where(Scan.id.in_(ids))).all())


def row_out(r: Row, numbers: dict[int, int]) -> dict:
    f = r.finding
    rule = RULES_BY_ID.get(f.rule_id)
    return {
        "id": str(f.id),
        "rule_id": f.rule_id,
        "rule_name": rule.name if rule else f.rule_id,
        "category": f.category,
        "severity": r.severity,
        "file_path": f.file_path,
        "line_start": f.line_start,
        "line_end": f.line_end,
        "message": f.message,
        "analysers": f.analysers,
        "status": f.status,
        "confidence": float(f.confidence) if f.confidence is not None else None,
        "first_scan_number": numbers.get(f.first_scan_id),
        "fixed_in_scan_number": numbers.get(f.fixed_in_scan_id) if f.fixed_in_scan_id else None,
    }


def rows_out(db: Session, rows: list[Row]) -> list[dict]:
    ids = {r.finding.first_scan_id for r in rows} | {
        r.finding.fixed_in_scan_id for r in rows if r.finding.fixed_in_scan_id
    }
    numbers = scan_numbers(db, ids)
    return [row_out(r, numbers) for r in rows]


def owned_finding(db: Session, project: Project, finding_id: UUID) -> Finding:
    finding = db.scalar(
        select(Finding).where(Finding.id == finding_id, Finding.project_id == project.id)
    )
    if finding is None:
        raise BusinessError(ErrorKind.NOT_FOUND, "not_found", "Finding not found.")
    return finding


def set_status(db: Session, project: Project, ids: list[UUID], status: str) -> list[Finding]:
    """FR8.6 / FR8.7: Open -> Ignored and Ignored -> Open. Only the system sets Fixed."""
    if not ids:
        raise BusinessError(ErrorKind.INVALID, "validation_error", "Select at least one finding.")
    findings = db.scalars(
        select(Finding).where(Finding.project_id == project.id, Finding.id.in_(ids))
    ).all()
    if len(findings) != len(set(ids)):
        raise BusinessError(ErrorKind.NOT_FOUND, "not_found", "Finding not found.")
    needed = "OPEN" if status == "IGNORED" else "IGNORED"
    wrong = [f for f in findings if f.status != needed]
    if wrong:
        verb = "ignored" if status == "IGNORED" else "reopened"
        raise BusinessError(
            ErrorKind.CONFLICT,
            "invalid_status",
            f"Only {needed.title()} findings can be {verb}.",
        )
    for f in findings:
        f.status = status
    db.commit()
    return list(findings)


def dashboard(db: Session, project: Project) -> dict:
    latest = scan_service.latest_scan(db, project.id)
    context = scan_service.source_context(project)
    names = (
        select(func.unnest(Finding.analysers).label("analyser"))
        .where(
            Finding.project_id == project.id,
            Finding.status == "OPEN",
            Finding.source_context == context,
        )
        .subquery()
    )
    by_analyser = dict(
        db.execute(select(names.c.analyser, func.count()).group_by(names.c.analyser)).all()
    )
    completed = completed_scans(db, project.id)
    latest_completed = completed[0] if completed else None
    previous = next(
        (
            s
            for s in completed[1:]
            if latest_completed and s.source_context == latest_completed.source_context
        ),
        None,
    )
    recent = db.scalars(
        select(Scan).where(Scan.project_id == project.id).order_by(Scan.scan_number.desc()).limit(5)
    ).all()
    return {
        "latest_scan": latest,
        "latest_completed_scan_number": latest_completed.scan_number if latest_completed else None,
        "open_by_severity": scan_service.open_counts(db, project.id, context),
        "open_by_analyser": {a: by_analyser.get(a, 0) for a in ANALYSERS},
        "changes": (
            {
                "scan_number": latest_completed.scan_number,
                "compared_with": (
                    {"scan_number": previous.scan_number, "scan_type": previous.scan_type}
                    if previous
                    else None
                ),
                "new": (latest_completed.summary or {}).get("new", 0),
                "fixed": (latest_completed.summary or {}).get("fixed", 0),
            }
            if latest_completed
            else None
        ),
        "recent_scans": list(recent),
        "active_scan": scan_service.active_scan(db, project.id),
    }
