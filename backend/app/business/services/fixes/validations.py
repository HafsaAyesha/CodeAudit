"""Starting validations, reading their results and approving passed fixes (FR9.7 to FR9.13)."""

from datetime import UTC, datetime, timedelta

from app.business.entities import Project, Validation
from app.business.exceptions import BusinessError, ErrorKind
from app.business.rules.catalogue import RULES_BY_ID
from app.business.services.fixes.apply import OVERLAP_MESSAGE, overlaps
from app.business.services.fixes.fixes import fixable_scan
from app.business.transactions import UnitOfWork
from app.core.config import get_settings
from app.persistence.redis import jobs as job_queue
from app.persistence.repositories import findings as findings_repo
from app.persistence.repositories import fixes as fixes_repo
from app.persistence.repositories import projects as projects_repo
from app.persistence.repositories import validations as validations_repo

# Tests replace this to run the job inline instead of through Redis.
_enqueue = None


def enqueue(validation_id: int) -> None:
    if _enqueue is not None:
        _enqueue(validation_id)
        return
    job_queue.dispatch(job_queue.VALIDATE_FIXES, validation_id)


def active_validation(uow: UnitOfWork, project_id: int) -> Validation | None:
    limit = get_settings().scan_time_limit_seconds + 10 * 60
    cutoff = datetime.now(UTC) - timedelta(seconds=limit)
    stale = validations_repo.stale_active(uow, project_id, cutoff)
    for v in stale:
        v.status = "FAILED"
        v.failure_reason = "The validation stopped responding and was cancelled."
        v.finished_at = datetime.now(UTC)
        validations_repo.save(uow, v)
    if stale:
        uow.commit()
    return validations_repo.active(uow, project_id)


def start(uow: UnitOfWork, project: Project, fix_ids: list[int]) -> Validation:
    ids = list(dict.fromkeys(fix_ids))
    if not ids:
        raise BusinessError(
            ErrorKind.INVALID, "validation_error", "Select at least one fix to validate."
        )
    projects_repo.lock(uow, project.id)
    if active_validation(uow, project.id):
        raise BusinessError(
            ErrorKind.CONFLICT, "validation_running", "A validation is already running."
        )
    scan = fixable_scan(uow, project)
    found = {s.id: s for s in fixes_repo.by_ids(uow, project.id, ids)}
    if len(found) != len(ids):
        raise BusinessError(ErrorKind.NOT_FOUND, "not_found", "Fix suggestion not found.")
    fixes = [found[i] for i in ids]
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
    v = validations_repo.add(
        uow, Validation(project_id=project.id, scan_id=scan.id, status="QUEUED"), ids
    )
    for s in fixes:
        s.approved = False
        fixes_repo.save(uow, s)
    uow.commit()
    enqueue(v.id)
    return validations_repo.get(uow, v.id) or v


def latest(uow: UnitOfWork, project: Project) -> Validation | None:
    return validations_repo.latest(uow, project.id)


def owned_validation(uow: UnitOfWork, project: Project, validation_id: int) -> Validation:
    v = validations_repo.get(uow, validation_id)
    if v is None or v.project_id != project.id:
        raise BusinessError(ErrorKind.NOT_FOUND, "not_found", "Validation not found.")
    return v


def validation_out(uow: UnitOfWork, v: Validation) -> dict:
    rows = []
    for vf in validations_repo.fixes(uow, v.id):
        s = fixes_repo.get(uow, vf.fix_suggestion_id)
        f = findings_repo.get(uow, s.finding_id) if s else None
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


def approve(uow: UnitOfWork, project: Project, v: Validation, fix_ids: list[int]) -> Validation:
    """FR9.13: only fixes this validation passed can be approved."""
    if v.status != "COMPLETED":
        raise BusinessError(
            ErrorKind.CONFLICT, "invalid_status", "This validation has not completed."
        )
    newest = latest(uow, project)
    if newest is None or newest.id != v.id:
        raise BusinessError(ErrorKind.CONFLICT, "invalid_status", "A newer validation exists.")
    ids = set(fix_ids)
    if not ids:
        raise BusinessError(
            ErrorKind.INVALID, "validation_error", "Select at least one passed fix."
        )
    by_id = {vf.fix_suggestion_id: vf for vf in validations_repo.fixes(uow, v.id)}
    for fid in ids:
        vf = by_id.get(fid)
        s = fixes_repo.get(uow, fid)
        if vf is None or vf.verdict != "PASSED" or s is None or s.status != "READY":
            raise BusinessError(
                ErrorKind.INVALID, "validation_error", "Only passed fixes can be approved."
            )
        if s.delivery_id is not None:
            raise BusinessError(
                ErrorKind.CONFLICT, "invalid_status", "This fix has already been delivered."
            )
    for fid in by_id:
        s = fixes_repo.get(uow, fid)
        if s is not None and s.delivery_id is None:
            s.approved = fid in ids
            fixes_repo.save(uow, s)
    uow.commit()
    return v
