"""Requesting, listing, retrying and rejecting AI fixes (FR8.8, FR8.15, FR9.1 to FR9.6)."""

from datetime import UTC, datetime
from uuid import UUID

from app.business.entities import Finding, FixSuggestion, Project, Scan
from app.business.enums import PROVIDERS
from app.business.exceptions import BusinessError, ErrorKind
from app.business.rules.catalogue import RULES_BY_ID
from app.business.services.findings.findings import completed_scans, resolve_scan
from app.business.services.profile import provider_keys
from app.business.transactions import UnitOfWork
from app.persistence.llm import get_provider
from app.persistence.redis import jobs as job_queue
from app.persistence.repositories import findings as findings_repo
from app.persistence.repositories import fixes as fixes_repo
from app.persistence.repositories import local_repositories as local_repos
from app.persistence.repositories import projects as projects_repo
from app.persistence.repositories import validations as validations_repo

MAX_PER_REQUEST = 10
NO_PROVIDER = "Add and verify an API key in Profile and Settings to request AI fixes."
CANCELLED_NEW_VERSION = (
    "Cancelled because a new version was uploaded. Scan the new version to request fixes."
)
CANCELLED_VALIDATION = "Cancelled because a new version was uploaded."

# Tests replace this to run generation inline instead of through Redis.
_enqueue = None


def enqueue(jobs: list[tuple[int, int]]) -> None:
    """jobs: (fix suggestion id, generation)."""
    if not jobs:
        return
    if _enqueue is not None:
        _enqueue(jobs)
        return
    job_queue.dispatch(job_queue.GENERATE_FIXES, [list(j) for j in jobs])


def is_current(uow: UnitOfWork, project: Project, scan: Scan) -> bool:
    """For a local project, only a scan of the current version can be fixed (FR8.8)."""
    if project.source_type != "LOCAL":
        return True
    repo = local_repos.get(uow, project.local_repository_id)
    return repo is not None and scan.head_revision == f"v{repo.latest_version}"


def fixable_scan(uow: UnitOfWork, project: Project) -> Scan:
    scan = resolve_scan(uow, project, None)
    if not is_current(uow, project, scan):
        raise BusinessError(
            ErrorKind.CONFLICT,
            "scan_outdated",
            "Scan the current version before requesting AI fixes.",
        )
    return scan


def _choose_provider(uow: UnitOfWork, project: Project, provider: str | None) -> str:
    if provider:
        provider = provider.upper()
        if provider not in PROVIDERS:
            raise BusinessError(ErrorKind.INVALID, "validation_error", "Unknown provider.")
        if provider_keys.usable_key(uow, project.user_id, provider) is None:
            label = get_provider(provider).label
            raise BusinessError(
                ErrorKind.CONFLICT, "no_provider", f"{label} has no verified key. {NO_PROVIDER}"
            )
        return provider
    default = provider_keys.default_provider(uow, project.user_id)
    if default is None:
        raise BusinessError(ErrorKind.CONFLICT, "no_provider", NO_PROVIDER)
    return default


def _start(s: FixSuggestion, provider: str, model: str, *, new: bool) -> None:
    s.provider = provider
    s.model = model
    s.status = "GENERATING"
    s.diff = s.edit = s.explanation = s.failure_reason = s.failure_kind = None
    s.approved = False
    if not new:
        s.generation += 1


def request_fixes(
    uow: UnitOfWork, project: Project, finding_ids: list[UUID], provider: str | None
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
    chosen = _choose_provider(uow, project, provider)
    model = provider_keys.model_for(uow, project.user_id, chosen)
    scan = fixable_scan(uow, project)
    findings = findings_repo.in_scan(uow, project.id, scan.id, ids)
    found = {f.id: f for f in findings}
    if len(found) != len(ids) or any(f.status != "OPEN" for f in findings):
        raise BusinessError(
            ErrorKind.INVALID,
            "validation_error",
            "Only Open findings from the latest completed scan can be fixed.",
        )
    existing = {s.finding_id: s for s in fixes_repo.for_scan_findings(uow, scan.id, ids)}
    out: list[FixSuggestion] = []
    jobs: list[FixSuggestion] = []
    for fid in ids:
        s = existing.get(fid)
        if s is not None and s.status == "GENERATING":
            out.append(s)  # already on its way
            continue
        if s is None:
            s = FixSuggestion(project_id=project.id, finding_id=fid, scan_id=scan.id, generation=1)
            _start(s, chosen, model, new=True)
            fixes_repo.add(uow, s)
        else:
            _start(s, chosen, model, new=False)
            fixes_repo.save(uow, s)
        out.append(s)
        jobs.append(s)
    uow.commit()
    enqueue([(s.id, s.generation) for s in jobs])
    return [fixes_repo.get(uow, s.id) or s for s in out]


def owned_suggestion(uow: UnitOfWork, project: Project, suggestion_id: int) -> FixSuggestion:
    s = fixes_repo.get(uow, suggestion_id)
    if s is None or s.project_id != project.id:
        raise BusinessError(ErrorKind.NOT_FOUND, "not_found", "Fix suggestion not found.")
    return s


def regenerate(uow: UnitOfWork, project: Project, s: FixSuggestion) -> FixSuggestion:
    """E9.5: Retry (Failed) or Request New Fix (Ready or Rejected)."""
    if s.status == "GENERATING":
        raise BusinessError(
            ErrorKind.CONFLICT, "invalid_status", "This fix is already being generated."
        )
    if s.delivery_id is not None:
        raise BusinessError(
            ErrorKind.CONFLICT, "invalid_status", "This fix has already been delivered."
        )
    scan = fixable_scan(uow, project)
    if s.scan_id != scan.id:
        raise BusinessError(
            ErrorKind.CONFLICT,
            "scan_outdated",
            "A newer scan exists. Request fixes from the latest findings.",
        )
    finding = findings_repo.get(uow, s.finding_id)
    if finding is None or finding.status != "OPEN":
        raise BusinessError(
            ErrorKind.CONFLICT, "invalid_status", "Only Open findings can be fixed."
        )
    provider = s.provider
    if provider_keys.usable_key(uow, project.user_id, provider) is None:
        provider = _choose_provider(uow, project, None)
    _start(s, provider, provider_keys.model_for(uow, project.user_id, provider), new=False)
    fixes_repo.save(uow, s)
    uow.commit()
    enqueue([(s.id, s.generation)])
    return fixes_repo.get(uow, s.id) or s


def reject(uow: UnitOfWork, s: FixSuggestion) -> FixSuggestion:
    """E9.6. A rejected suggestion cannot be validated."""
    if s.status != "READY" or s.delivery_id is not None:
        raise BusinessError(
            ErrorKind.CONFLICT, "invalid_status", "Only a ready, undelivered fix can be rejected."
        )
    s.status = "REJECTED"
    s.approved = False
    fixes_repo.save(uow, s)
    uow.commit()
    return fixes_repo.get(uow, s.id) or s


def cancel_for_project(uow: UnitOfWork, project_id: int, reason: str) -> None:
    """Fail the project's queued or running validations (they are not committed here)."""
    for v in validations_repo.all_active(uow, project_id):
        v.status = "FAILED"
        v.failure_reason = reason
        v.finished_at = datetime.now(UTC)
        validations_repo.save(uow, v)


def cancel_for_new_version(uow: UnitOfWork, repo_id: int) -> None:
    """FR3.19: a new local version cancels unfinished fix requests and validations of the
    old one."""
    for project_id in projects_repo.ids_for_local_repository(uow, repo_id):
        for s in fixes_repo.generating(uow, project_id):
            s.status = "FAILED"
            s.failure_reason = CANCELLED_NEW_VERSION
            s.failure_kind = "CANCELLED"
            fixes_repo.save(uow, s)
        cancel_for_project(uow, project_id, CANCELLED_VALIDATION)


def listing(uow: UnitOfWork, project: Project) -> dict:
    """MK9.1: the cards for the latest completed scan."""
    completed = completed_scans(uow, project.id)
    scan = completed[0] if completed else None
    current = scan is not None and is_current(uow, project, scan)
    items: list[dict] = []
    if scan is not None:
        verdicts = validations_repo.latest_verdicts(uow, project.id)
        items = [
            {**suggestion_out(s, f), "verdict": verdicts.get(s.id)}
            for s, f in fixes_repo.with_findings(uow, project.id, scan.id)
        ]
    return {
        "scan_number": scan.scan_number if scan else None,
        "scan_is_current": current,
        "items": items,
    }


def suggestion_view(uow: UnitOfWork, s: FixSuggestion) -> dict:
    finding = findings_repo.get(uow, s.finding_id)
    assert finding is not None
    return suggestion_out(s, finding)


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
