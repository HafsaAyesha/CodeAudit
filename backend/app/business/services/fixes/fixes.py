"""Requesting, listing, retrying and rejecting AI fixes (FR8.8, FR8.15, FR9.1 to FR9.6)."""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.business.exceptions import BusinessError, ErrorKind
from app.business.rules.catalogue import RULES_BY_ID
from app.business.services.findings.findings import resolve_scan
from app.business.services.profile import provider_keys
from app.persistence.database.models import (
    Finding,
    FixSuggestion,
    LocalRepository,
    Project,
    Scan,
    ScanFinding,
    Validation,
    ValidationFix,
)
from app.persistence.database.models.ai import PROVIDERS
from app.persistence.llm import get_provider

MAX_PER_REQUEST = 10
NO_PROVIDER = "Add and verify an API key in Profile and Settings to request AI fixes."
CANCELLED_NEW_VERSION = (
    "Cancelled because a new version was uploaded. Scan the new version to request fixes."
)

# Tests replace this to run generation inline instead of through Redis.
_enqueue = None


def enqueue(jobs: list[tuple[int, int]]) -> None:
    """jobs: (fix suggestion id, generation)."""
    if not jobs:
        return
    if _enqueue is not None:
        _enqueue(jobs)
        return
    from app.workers.tasks.jobs import generate_fixes_task

    generate_fixes_task.delay([list(j) for j in jobs])


def is_current(db: Session, project: Project, scan: Scan) -> bool:
    """For a local project, only a scan of the current version can be fixed (FR8.8)."""
    if project.source_type != "LOCAL":
        return True
    repo = db.get(LocalRepository, project.local_repository_id)
    return repo is not None and scan.head_revision == f"v{repo.latest_version}"


def _fixable_scan(db: Session, project: Project) -> Scan:
    scan = resolve_scan(db, project, None)
    if not is_current(db, project, scan):
        raise BusinessError(
            ErrorKind.CONFLICT,
            "scan_outdated",
            "Scan the current version before requesting AI fixes.",
        )
    return scan


def _choose_provider(db: Session, project: Project, provider: str | None) -> str:
    if provider:
        provider = provider.upper()
        if provider not in PROVIDERS:
            raise BusinessError(ErrorKind.INVALID, "validation_error", "Unknown provider.")
        if provider_keys.usable_key(db, project.user_id, provider) is None:
            label = get_provider(provider).label
            raise BusinessError(
                ErrorKind.CONFLICT, "no_provider", f"{label} has no verified key. {NO_PROVIDER}"
            )
        return provider
    default = provider_keys.default_provider(db, project.user_id)
    if default is None:
        raise BusinessError(ErrorKind.CONFLICT, "no_provider", NO_PROVIDER)
    return default


def _start(s: FixSuggestion, provider: str, *, new: bool) -> None:
    s.provider = provider
    s.model = get_provider(provider).model
    s.status = "GENERATING"
    s.diff = s.edit = s.explanation = s.failure_reason = s.failure_kind = None
    s.approved = False
    if not new:
        s.generation += 1


def request_fixes(
    db: Session, project: Project, finding_ids: list[UUID], provider: str | None
) -> list[FixSuggestion]:
    ids = list(dict.fromkeys(finding_ids))
    if not ids:
        raise BusinessError(ErrorKind.INVALID, "validation_error", "Select at least one finding.")
    if len(ids) > MAX_PER_REQUEST:
        raise BusinessError(
            ErrorKind.INVALID,
            "validation_error",
            f"Select at most {MAX_PER_REQUEST} findings per request.",
        )
    chosen = _choose_provider(db, project, provider)
    scan = _fixable_scan(db, project)
    findings = db.scalars(
        select(Finding)
        .join(ScanFinding, ScanFinding.finding_id == Finding.id)
        .where(
            Finding.id.in_(ids),
            Finding.project_id == project.id,
            ScanFinding.scan_id == scan.id,
        )
    ).all()
    found = {f.id: f for f in findings}
    if len(found) != len(ids) or any(f.status != "OPEN" for f in findings):
        raise BusinessError(
            ErrorKind.INVALID,
            "validation_error",
            "Only Open findings from the latest completed scan can be fixed.",
        )
    existing = {
        s.finding_id: s
        for s in db.scalars(
            select(FixSuggestion).where(
                FixSuggestion.scan_id == scan.id, FixSuggestion.finding_id.in_(ids)
            )
        ).all()
    }
    out: list[FixSuggestion] = []
    jobs: list[FixSuggestion] = []
    for fid in ids:
        s = existing.get(fid)
        if s is not None and s.status == "GENERATING":
            out.append(s)  # already on its way
            continue
        if s is None:
            s = FixSuggestion(project_id=project.id, finding_id=fid, scan_id=scan.id, generation=1)
            _start(s, chosen, new=True)
            db.add(s)
        else:
            _start(s, chosen, new=False)
        out.append(s)
        jobs.append(s)
    db.commit()
    enqueue([(s.id, s.generation) for s in jobs])
    return out


def owned_suggestion(db: Session, project: Project, suggestion_id: int) -> FixSuggestion:
    s = db.get(FixSuggestion, suggestion_id)
    if s is None or s.project_id != project.id:
        raise BusinessError(ErrorKind.NOT_FOUND, "not_found", "Fix suggestion not found.")
    return s


def regenerate(db: Session, project: Project, s: FixSuggestion) -> FixSuggestion:
    """E9.5: Retry (Failed) or Request New Fix (Ready or Rejected)."""
    if s.status == "GENERATING":
        raise BusinessError(
            ErrorKind.CONFLICT, "invalid_status", "This fix is already being generated."
        )
    if s.delivery_id is not None:
        raise BusinessError(
            ErrorKind.CONFLICT, "invalid_status", "This fix has already been delivered."
        )
    scan = _fixable_scan(db, project)
    if s.scan_id != scan.id:
        raise BusinessError(
            ErrorKind.CONFLICT,
            "scan_outdated",
            "A newer scan exists. Request fixes from the latest findings.",
        )
    finding = db.get(Finding, s.finding_id)
    if finding is None or finding.status != "OPEN":
        raise BusinessError(
            ErrorKind.CONFLICT, "invalid_status", "Only Open findings can be fixed."
        )
    provider = s.provider
    if provider_keys.usable_key(db, project.user_id, provider) is None:
        provider = _choose_provider(db, project, None)
    _start(s, provider, new=False)
    db.commit()
    enqueue([(s.id, s.generation)])
    return s


def reject(db: Session, s: FixSuggestion) -> FixSuggestion:
    """E9.6. A rejected suggestion cannot be validated."""
    if s.status != "READY" or s.delivery_id is not None:
        raise BusinessError(
            ErrorKind.CONFLICT, "invalid_status", "Only a ready, undelivered fix can be rejected."
        )
    s.status = "REJECTED"
    s.approved = False
    db.commit()
    return s


def cancel_for_new_version(db: Session, repo_id: int) -> None:
    """FR3.19: a new local version cancels unfinished fix requests of the old one."""
    project = db.scalar(select(Project).where(Project.local_repository_id == repo_id))
    if project is None:
        return
    for s in db.scalars(
        select(FixSuggestion).where(
            FixSuggestion.project_id == project.id, FixSuggestion.status == "GENERATING"
        )
    ).all():
        s.status = "FAILED"
        s.failure_reason = CANCELLED_NEW_VERSION
        s.failure_kind = "CANCELLED"
    from app.business.services.fixes.validations import cancel_for_project

    cancel_for_project(db, project.id, "Cancelled because a new version was uploaded.")


def listing(db: Session, project: Project) -> dict:
    """MK9.1: the cards for the latest completed scan."""
    from app.business.services.findings.findings import completed_scans

    completed = completed_scans(db, project.id)
    scan = completed[0] if completed else None
    current = bool(scan) and is_current(db, project, scan)  # type: ignore[arg-type]
    items: list[dict] = []
    if scan is not None:
        rows = db.execute(
            select(FixSuggestion, Finding)
            .join(Finding, Finding.id == FixSuggestion.finding_id)
            .where(FixSuggestion.project_id == project.id, FixSuggestion.scan_id == scan.id)
            .order_by(FixSuggestion.id)
        ).all()
        verdicts: dict[int, str | None] = {}
        for vf_id, verdict in db.execute(
            select(ValidationFix.fix_suggestion_id, ValidationFix.verdict)
            .join(Validation, Validation.id == ValidationFix.validation_id)
            .where(Validation.project_id == project.id)
            .order_by(Validation.id.desc())
        ).all():
            verdicts.setdefault(vf_id, verdict)
        items = [{**suggestion_out(s, f), "verdict": verdicts.get(s.id)} for s, f in rows]
    return {
        "scan_number": scan.scan_number if scan else None,
        "scan_is_current": current,
        "items": items,
    }


def suggestion_out(s: FixSuggestion, f: Finding) -> dict:
    return {
        "id": s.id,
        "status": s.status,
        "provider": s.provider,
        "provider_label": get_provider(s.provider).label,
        "model": s.model,
        "diff": s.diff,
        "file": (s.edit or {}).get("file") or f.file_path,
        "explanation": s.explanation,
        "failure_reason": s.failure_reason,
        "failure_kind": s.failure_kind,
        "approved": s.approved,
        "delivered": s.delivery_id is not None,
        "edit_range": (
            {k: s.edit[k] for k in ("file", "start_line", "end_line")} if s.edit else None
        ),
        "updated_at": s.updated_at,
        "finding": {
            "id": str(f.id),
            "rule_id": f.rule_id,
            "rule_name": RULES_BY_ID[f.rule_id].name if f.rule_id in RULES_BY_ID else f.rule_id,
            "severity": f.severity,
            "category": f.category,
            "message": f.message,
            "file_path": f.file_path,
            "line_start": f.line_start,
            "line_end": f.line_end,
            "status": f.status,
        },
    }
