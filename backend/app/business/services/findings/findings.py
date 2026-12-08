"""Findings of a scan: listing, filtering, sorting and status changes (FR8.1 to FR8.7, FR8.12
to FR8.14), plus the dashboard summary (FR6.2 to FR6.6)."""

from dataclasses import dataclass, field
from decimal import Decimal
from uuid import UUID

from app.business.entities import AnalyserRun, Finding, Project, Scan
from app.business.exceptions import BusinessError, ErrorKind
from app.business.rules.catalogue import ANALYSERS, RULES_BY_ID, SEVERITIES
from app.business.services.scans import scans as scan_service
from app.business.transactions import UnitOfWork
from app.persistence.repositories import findings as findings_repo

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


def architecture_ran(runs: list[AnalyserRun]) -> bool:
    return any(r.analyser == "ARCHITECTURE" and r.status == "DONE" for r in runs)


def completed_scans(uow: UnitOfWork, project_id: int) -> list[Scan]:
    return findings_repo.completed_scans(uow, project_id)


def resolve_scan(uow: UnitOfWork, project: Project, scan_number: int | None) -> Scan:
    scan = findings_repo.completed_scan(uow, project.id, scan_number)
    if scan is None:
        if scan_number is None:
            raise BusinessError(ErrorKind.NOT_FOUND, "no_completed_scan", "No completed scan yet.")
        raise BusinessError(ErrorKind.NOT_FOUND, "not_found", "Scan not found or not completed.")
    return scan


def scan_rows(uow: UnitOfWork, scan: Scan) -> list[Row]:
    """Findings the scan reported, plus those it marked Fixed."""
    rows = [Row(f, sev, ev, True) for f, sev, ev in findings_repo.reported_by(uow, scan.id)]
    fixed = findings_repo.fixed_in(uow, scan.id)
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


def scan_numbers(uow: UnitOfWork, ids: set[int]) -> dict[int, int]:
    return findings_repo.scan_numbers(uow, ids)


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


def rows_out(uow: UnitOfWork, rows: list[Row]) -> list[dict]:
    ids = {r.finding.first_scan_id for r in rows} | {
        r.finding.fixed_in_scan_id for r in rows if r.finding.fixed_in_scan_id
    }
    numbers = scan_numbers(uow, ids)
    return [row_out(r, numbers) for r in rows]


def owned_finding(uow: UnitOfWork, project: Project, finding_id: UUID) -> Finding:
    finding = findings_repo.owned(uow, project.id, finding_id)
    if finding is None:
        raise BusinessError(ErrorKind.NOT_FOUND, "not_found", "Finding not found.")
    return finding


def set_status(uow: UnitOfWork, project: Project, ids: list[UUID], status: str) -> list[Finding]:
    """FR8.6 / FR8.7: Open -> Ignored and Ignored -> Open. Only the system sets Fixed."""
    if not ids:
        raise BusinessError(ErrorKind.INVALID, "validation_error", "Select at least one finding.")
    findings = findings_repo.by_ids(uow, project.id, ids)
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
        findings_repo.save(uow, f)
    uow.commit()
    return list(findings)


def dashboard(uow: UnitOfWork, project: Project) -> dict:
    latest = scan_service.latest_scan(uow, project.id)
    context = scan_service.source_context(project)
    by_analyser = findings_repo.open_counts_by_analyser(uow, project.id, context)
    completed = completed_scans(uow, project.id)
    latest_completed = completed[0] if completed else None
    previous = next(
        (
            s
            for s in completed[1:]
            if latest_completed and s.source_context == latest_completed.source_context
        ),
        None,
    )
    recent = findings_repo.recent_scans(uow, project.id, 5)
    active = scan_service.active_scan(uow, project.id)
    return {
        "latest_scan": scan_service.scan_view(uow, latest) if latest else None,
        "latest_completed_scan_number": latest_completed.scan_number if latest_completed else None,
        "open_by_severity": scan_service.open_counts(uow, project.id, context),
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
        "recent_scans": [scan_service.scan_view(uow, s) for s in recent],
        "active_scan": scan_service.scan_view(uow, active) if active else None,
    }


def findings_page(
    uow: UnitOfWork, project: Project, scan_number: int | None, filters: Filters
) -> dict:
    """FR8.1 to FR8.4: one completed scan's findings, filtered and sorted."""
    selected = resolve_scan(uow, project, scan_number)
    rows = scan_rows(uow, selected)
    shown = apply_filters(rows, filters)
    completed = completed_scans(uow, project.id)
    view = scan_service.scan_view(uow, selected)
    return {
        "scan": view,
        "is_latest": completed[0].id == selected.id,
        "scans": [
            {
                "scan_number": s.scan_number,
                "scan_type": s.scan_type,
                "head_revision": s.head_revision,
                "finished_at": s.finished_at,
            }
            for s in completed
        ],
        "total": len(rows),
        "count": len(shown),
        "facets": {
            "categories": sorted({r.finding.category for r in rows}),
            "files": sorted({r.finding.file_path for r in rows}),
            "analysers": [a for a in ANALYSERS if any(a in r.finding.analysers for r in rows)],
        },
        "architecture_ran": architecture_ran(view.runs),
        "items": rows_out(uow, shown),
    }


def finding_detail(
    uow: UnitOfWork, project: Project, finding_id: UUID, scan_number: int | None
) -> dict:
    """FR8.12 to FR8.14: location, code, evidence per analyser and status history."""
    finding = owned_finding(uow, project, finding_id)
    evidence = finding.evidence
    severity = finding.severity
    if scan_number is not None:
        selected = resolve_scan(uow, project, scan_number)
        sf = findings_repo.scan_finding(uow, selected.id, finding.id)
        if sf is not None:
            evidence, severity = sf.evidence, sf.severity
    out = rows_out(uow, [Row(finding, severity, evidence, True)])[0]
    numbers = scan_numbers(uow, {finding.last_scan_id})
    rule = RULES_BY_ID.get(finding.rule_id)
    return {
        **out,
        "rule_description": rule.description if rule else None,
        "default_severity": rule.severity if rule else None,
        "evidence": evidence,
        "last_scan_number": numbers.get(finding.last_scan_id),
    }
