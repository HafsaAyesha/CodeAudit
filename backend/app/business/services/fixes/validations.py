"""Starting validations, reading their results and approving passed fixes (FR9.7 to FR9.13)."""

from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.business.exceptions import BusinessError, ErrorKind
from app.business.rules.catalogue import RULES_BY_ID
from app.business.services.fixes.apply import OVERLAP_MESSAGE, overlaps
from app.business.services.fixes.fixes import _fixable_scan
from app.core.config import get_settings
from app.persistence.database.models import (
    Finding,
    FixSuggestion,
    Project,
    Validation,
    ValidationFix,
)
from app.persistence.database.models.ai import ACTIVE_VALIDATION_STATUSES

# Tests replace this to run the job inline instead of through Redis.
_enqueue = None


def enqueue(validation_id: int) -> None:
    if _enqueue is not None:
        _enqueue(validation_id)
        return
    from app.workers.tasks.jobs import validate_fixes_task

    validate_fixes_task.delay(validation_id)


def active_validation(db: Session, project_id: int) -> Validation | None:
    limit = get_settings().scan_time_limit_seconds + 10 * 60
    cutoff = datetime.now(UTC) - timedelta(seconds=limit)
    stale = db.scalars(
        select(Validation).where(
            Validation.project_id == project_id,
            Validation.status.in_(ACTIVE_VALIDATION_STATUSES),
            Validation.queued_at < cutoff,
        )
    ).all()
    for v in stale:
        v.status = "FAILED"
        v.failure_reason = "The validation stopped responding and was cancelled."
        v.finished_at = datetime.now(UTC)
    if stale:
        db.commit()
    return db.scalar(
        select(Validation)
        .where(
            Validation.project_id == project_id,
            Validation.status.in_(ACTIVE_VALIDATION_STATUSES),
        )
        .order_by(Validation.id.desc())
    )


def start(db: Session, project: Project, fix_ids: list[int]) -> Validation:
    ids = list(dict.fromkeys(fix_ids))
    if not ids:
        raise BusinessError(
            ErrorKind.INVALID, "validation_error", "Select at least one fix to validate."
        )
    db.execute(select(Project.id).where(Project.id == project.id).with_for_update())
    if active_validation(db, project.id):
        raise BusinessError(
            ErrorKind.CONFLICT, "validation_running", "A validation is already running."
        )
    scan = _fixable_scan(db, project)
    fixes = db.scalars(
        select(FixSuggestion).where(
            FixSuggestion.id.in_(ids), FixSuggestion.project_id == project.id
        )
    ).all()
    if len(fixes) != len(ids):
        raise BusinessError(ErrorKind.NOT_FOUND, "not_found", "Fix suggestion not found.")
    for s in fixes:
        if s.status != "READY" or not s.edit:
            raise BusinessError(
                ErrorKind.INVALID,
                "validation_error",
                "Only ready fixes can be validated (not rejected ones).",
            )
        if s.scan_id != scan.id:
            raise BusinessError(
                ErrorKind.CONFLICT, "scan_outdated", "A newer scan exists. Request fixes again."
            )
        if s.delivery_id is not None:
            raise BusinessError(
                ErrorKind.CONFLICT, "invalid_status", "This fix has already been delivered."
            )
    for i, a in enumerate(fixes):
        for b in fixes[i + 1 :]:
            if overlaps(a.edit, b.edit):
                raise BusinessError(ErrorKind.INVALID, "fixes_overlap", OVERLAP_MESSAGE)
    v = Validation(project_id=project.id, scan_id=scan.id, status="QUEUED")
    v.fixes = [ValidationFix(fix_suggestion_id=s.id, new_findings=[]) for s in fixes]
    for s in fixes:
        s.approved = False
    db.add(v)
    db.commit()
    enqueue(v.id)
    return v


def latest(db: Session, project: Project) -> Validation | None:
    return db.scalar(
        select(Validation).where(Validation.project_id == project.id).order_by(Validation.id.desc())
    )


def owned_validation(db: Session, project: Project, validation_id: int) -> Validation:
    v = db.get(Validation, validation_id)
    if v is None or v.project_id != project.id:
        raise BusinessError(ErrorKind.NOT_FOUND, "not_found", "Validation not found.")
    return v


def validation_out(db: Session, v: Validation) -> dict:
    rows = []
    for vf in v.fixes:
        s = db.get(FixSuggestion, vf.fix_suggestion_id)
        f = db.get(Finding, s.finding_id) if s else None
        rows.append(
            {
                "fix_id": vf.fix_suggestion_id,
                "rule_id": f.rule_id if f else None,
                "rule_name": RULES_BY_ID[f.rule_id].name
                if f and f.rule_id in RULES_BY_ID
                else None,
                "file": (s.edit or {}).get("file") if s else None,
                "line": f.line_start if f else None,
                "verdict": vf.verdict,
                "verdict_reason": vf.verdict_reason,
                "target_resolved": vf.target_resolved,
                "new_findings": vf.new_findings,
                "approved": bool(s and s.approved),
                "delivered": bool(s and s.delivery_id),
                "fix_status": s.status if s else None,
            }
        )
    return {
        "id": v.id,
        "status": v.status,
        "current_stage": v.current_stage,
        "failure_reason": v.failure_reason,
        "queued_at": v.queued_at,
        "finished_at": v.finished_at,
        "fixes": rows,
    }


def approve(db: Session, project: Project, v: Validation, fix_ids: list[int]) -> Validation:
    """FR9.13: only fixes this validation passed can be approved."""
    if v.status != "COMPLETED":
        raise BusinessError(
            ErrorKind.CONFLICT, "invalid_status", "This validation has not completed."
        )
    newest = latest(db, project)
    if newest is None or newest.id != v.id:
        raise BusinessError(ErrorKind.CONFLICT, "invalid_status", "A newer validation exists.")
    ids = set(fix_ids)
    if not ids:
        raise BusinessError(
            ErrorKind.INVALID, "validation_error", "Select at least one passed fix."
        )
    by_id = {vf.fix_suggestion_id: vf for vf in v.fixes}
    for fid in ids:
        vf = by_id.get(fid)
        s = db.get(FixSuggestion, fid)
        if vf is None or vf.verdict != "PASSED" or s is None or s.status != "READY":
            raise BusinessError(
                ErrorKind.INVALID, "validation_error", "Only passed fixes can be approved."
            )
        if s.delivery_id is not None:
            raise BusinessError(
                ErrorKind.CONFLICT, "invalid_status", "This fix has already been delivered."
            )
    for fid in by_id:
        s = db.get(FixSuggestion, fid)
        if s is not None and s.delivery_id is None:
            s.approved = fid in ids
    db.commit()
    return v


def cancel_for_project(db: Session, project_id: int, reason: str) -> None:
    for v in db.scalars(
        select(Validation).where(
            Validation.project_id == project_id,
            Validation.status.in_(ACTIVE_VALIDATION_STATUSES),
        )
    ).all():
        v.status = "FAILED"
        v.failure_reason = reason
        v.finished_at = datetime.now(UTC)
