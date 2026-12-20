"""Creating and querying scans (FR6.9 to FR6.14, FR7, FR12.1)."""

import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from app.business.entities import AnalyserRun, GitHubConnection, Project, Scan
from app.business.exceptions import BusinessError, ErrorKind
from app.business.rules.catalogue import ANALYSER_NAMES, ANALYSERS, SEVERITIES
from app.business.rules.registry import availability, get_analyser
from app.business.services.repositories import github_connections as github_connections_service
from app.business.transactions import UnitOfWork
from app.business.workflows import scan as scan_workflow
from app.core.config import get_settings
from app.persistence.github import client as github
from app.persistence.redis import jobs
from app.persistence.repositories import findings as findings_repo
from app.persistence.repositories import github_connections
from app.persistence.repositories import projects as projects_repo
from app.persistence.repositories import scans as scans_repo

# Tests replace this to run the job inline instead of through Redis.
_enqueue = None


def enqueue(scan_id: int) -> None:
    if _enqueue is not None:
        _enqueue(scan_id)
        return
    if get_settings().scans_run_by_request:
        return  # no worker: the app asks for the run (run_queued)
    jobs.dispatch(jobs.RUN_SCAN, scan_id)


def _expire_stale(uow: UnitOfWork, project_id: int) -> None:
    """A scan whose worker died stays RUNNING forever; fail it once well past the limit."""
    limit = get_settings().scan_time_limit_seconds + 10 * 60
    cutoff = datetime.now(UTC) - timedelta(seconds=limit)
    stale = scans_repo.stale_active(uow, project_id, cutoff)
    for scan in stale:
        scan.status = "FAILED"
        scan.failure_reason = "The scan stopped responding and was cancelled."
        scan.finished_at = datetime.now(UTC)
        scans_repo.save(uow, scan)
    if stale:
        uow.commit()


def active_scan(uow: UnitOfWork, project_id: int) -> Scan | None:
    _expire_stale(uow, project_id)
    return scans_repo.active(uow, project_id)


def source_context(project: Project) -> str:
    if project.source_type == "LOCAL":
        return f"local:{project.local_repository_id}"
    return f"branch:{project.branch}"


@dataclass
class DiffTarget:
    mode: str  # PULL_REQUEST | REVISIONS
    base_ref: str
    head_ref: str
    base_sha: str
    head_sha: str
    pr_number: int | None = None
    pr_title: str | None = None

    @property
    def context(self) -> str:
        if self.mode == "PULL_REQUEST":
            return f"pr:{self.pr_number}"
        return f"compare:{self.base_ref}...{self.head_ref}"


def require_github_repository(uow: UnitOfWork, project: Project) -> tuple[GitHubConnection, str]:
    """FR3.11: a GitHub project is scanned only while the user's installation is valid and
    still grants its repository. Returns the connection and the repository's current name."""
    conn = github_connections.for_user(uow, project.user_id)
    if conn is None or conn.status != "CONNECTED":
        raise BusinessError(ErrorKind.CONFLICT, "github_invalid", "GitHub authorization required.")
    try:
        repo = github.ensure_repository(
            conn.installation_id, project.github_repo_full_name or "", project.github_repo_id
        )
    except github.GitHubError as exc:
        raise github_connections_service.failure(uow, conn, exc) from exc
    return conn, repo.full_name


def resolve_diff(
    uow: UnitOfWork,
    project: Project,
    mode: str | None,
    pr_number: int | None,
    base: str | None,
    head: str | None,
) -> DiffTarget:
    """Check a diff-aware request against GitHub (FR6.11 to FR6.13, E6.7)."""
    if project.source_type != "GITHUB":
        raise BusinessError(
            ErrorKind.INVALID,
            "validation_error",
            "Diff-aware scans are available for GitHub projects only.",
        )
    conn, repo = require_github_repository(uow, project)
    try:
        if mode == "PULL_REQUEST":
            if not pr_number:
                raise BusinessError(ErrorKind.INVALID, "validation_error", "Select a Pull Request.")
            pr = github.get_pull_request(conn.installation_id, repo, pr_number)
            if pr.state != "open":
                raise BusinessError(
                    ErrorKind.INVALID, "validation_error", f"Pull Request #{pr_number} is not open."
                )
            if pr.base_ref != project.branch:
                raise BusinessError(
                    ErrorKind.INVALID,
                    "validation_error",
                    f"Pull Request #{pr_number} does not target {project.branch}.",
                )
            return DiffTarget(
                "PULL_REQUEST",
                pr.base_ref,
                pr.head_ref,
                pr.base_sha,
                pr.head_sha,
                pr.number,
                pr.title,
            )
        if mode == "REVISIONS":
            base, head = (base or "").strip(), (head or "").strip()
            if not base or not head:
                raise BusinessError(
                    ErrorKind.INVALID, "validation_error", "Choose a base and a head."
                )
            if base == head:
                raise BusinessError(
                    ErrorKind.INVALID, "validation_error", "Base and head must be different."
                )
            base_sha = github.resolve_ref(conn.installation_id, repo, base)
            head_sha = github.resolve_ref(conn.installation_id, repo, head)
            # FR6.12 on what the names point to: a branch and its head SHA differ as names.
            if base_sha == head_sha:
                raise BusinessError(
                    ErrorKind.INVALID,
                    "validation_error",
                    "Base and head point to the same commit.",
                )
            return DiffTarget("REVISIONS", base, head, base_sha, head_sha)
    except github.GitHubError as exc:
        if exc.auth_failed:
            github_connections_service.mark_invalid_on_auth_failure(uow, conn, exc)
            raise BusinessError(
                ErrorKind.CONFLICT, "github_invalid", "GitHub authorization required."
            ) from exc
        raise BusinessError(
            ErrorKind.INVALID if exc.status == 404 else ErrorKind.UPSTREAM_ERROR,
            "github_error",
            str(exc),
        ) from exc
    raise BusinessError(ErrorKind.INVALID, "validation_error", "Choose Pull Request or Revisions.")


def create_scan(
    uow: UnitOfWork, project: Project, analysers: list[str], diff: DiffTarget | None = None
) -> Scan:
    # Lock the project row so two requests cannot both start a scan (one active scan).
    projects_repo.lock(uow, project.id)
    if active_scan(uow, project.id):
        raise BusinessError(
            ErrorKind.CONFLICT, "scan_running", "A scan is already running for this project."
        )
    config = projects_repo.configuration(uow, project.id)
    available = availability()
    if not analysers:
        raise BusinessError(
            ErrorKind.INVALID, "validation_error", "Select at least one analysis module."
        )
    for a in analysers:
        if a not in config.enabled_analysers:
            raise BusinessError(
                ErrorKind.INVALID, "validation_error", f"{a} is not enabled for this project."
            )
        if not available.get(a, (False, None))[0]:
            raise BusinessError(
                ErrorKind.INVALID, "validation_error", f"{a} is not available on this server."
            )
    number = scans_repo.next_number(uow, project.id)
    ordered = [a for a in ANALYSERS if a in analysers]
    scan = Scan(
        project_id=project.id,
        scan_number=number,
        scan_type="DIFF_AWARE" if diff else "FULL",
        diff_mode=diff.mode if diff else None,
        pr_number=diff.pr_number if diff else None,
        base_revision=diff.base_sha if diff else None,
        head_revision=diff.head_sha if diff else None,
        source_context=diff.context if diff else source_context(project),
        selected_analysers=ordered,
        config_snapshot={
            "rule_settings": config.rule_settings,
            "thresholds": config.thresholds,
            "exclusions": config.exclusions,
            "architecture": architecture_of(uow, project),
            "analyser_versions": {a: get_analyser(a).version for a in ordered},
            "ml_model_version": None,
            "diff": (
                {
                    "mode": diff.mode,
                    "base_ref": diff.base_ref,
                    "head_ref": diff.head_ref,
                    "pr_title": diff.pr_title,
                    "pr_comments": diff.mode == "PULL_REQUEST" and config.pr_comments_enabled,
                }
                if diff
                else None
            ),
        },
        status="QUEUED",
        warnings=[],
    )
    scans_repo.add(uow, scan, ordered)
    uow.commit()
    return scan


def open_counts(uow: UnitOfWork, project_id: int, source: str | None = None) -> dict[str, int]:
    counts = findings_repo.open_counts_by_severity(uow, project_id, source)
    return {s: counts.get(s, 0) for s in SEVERITIES}


def latest_scan(uow: UnitOfWork, project_id: int) -> Scan | None:
    return scans_repo.latest(uow, project_id)


def architecture_of(uow: UnitOfWork, project: Project) -> dict:
    """The layer map a scan records in its configuration snapshot (FR5.1 to FR5.6)."""
    layers = projects_repo.layers(uow, project.id)
    names = {layer.id: layer.name for layer in layers}
    deps = projects_repo.layer_dependencies(uow, list(names))
    return {
        "layers": [{"name": layer.name, "paths": layer.paths} for layer in layers],
        "allowed": [[names[d.from_layer_id], names[d.to_layer_id]] for d in deps],
    }


# ----------------------------------------------------------------------------- views


@dataclass
class ScanView:
    scan: Scan
    runs: list[AnalyserRun]


def _views(uow: UnitOfWork, scans: list[Scan]) -> list[ScanView]:
    runs = scans_repo.runs_for(uow, [s.id for s in scans])
    return [ScanView(s, runs[s.id]) for s in scans]


def scan_view(uow: UnitOfWork, scan: Scan) -> ScanView:
    return ScanView(scan, scans_repo.runs(uow, scan.id))


def scan_options(uow: UnitOfWork, project: Project) -> dict:
    """What the Start Scan dialog may offer (E6.5, E6.9)."""
    config = projects_repo.configuration(uow, project.id)
    available = availability()
    return {
        "analysers": [
            {
                "id": a,
                "name": ANALYSER_NAMES[a],
                "enabled": a in config.enabled_analysers,
                "available": available[a][0],
                "unavailable_reason": available[a][1],
            }
            for a in ANALYSERS
        ],
        # LI-7: diff-aware scans and PR comments are for GitHub projects only.
        "diff_aware_supported": project.source_type == "GITHUB",
        "pr_comments_enabled": project.source_type == "GITHUB" and config.pr_comments_enabled,
        "has_layers": projects_repo.has_layers(uow, project.id),
        "active_scan": active_scan(uow, project.id) is not None,
    }


def start_scan(
    uow: UnitOfWork,
    project: Project,
    scan_type: str,
    analysers: list[str],
    diff_mode: str | None,
    pr_number: int | None,
    base: str | None,
    head: str | None,
) -> ScanView:
    diff = None
    if scan_type == "DIFF_AWARE":
        # GitHub is asked before the project row is locked for creating the scan.
        diff = resolve_diff(uow, project, diff_mode, pr_number, base, head)
    elif project.source_type == "GITHUB":
        require_github_repository(uow, project)  # FR3.11, checked again in the worker
    scan = create_scan(uow, project, analysers, diff)
    enqueue(scan.id)
    fresh = scans_repo.get(uow, scan.id)
    assert fresh is not None
    return scan_view(uow, fresh)


def run_queued(uow: UnitOfWork, project: Project, scan_number: int) -> ScanView:
    """Run a queued scan within this request, where there is no worker (JOB_RUNNER=request).

    The app calls this once it shows a queued scan. Only one call starts the scan (the claim
    in the workflow); later calls, and calls for a scan that has started, return it as it is.
    """
    if not get_settings().scans_run_by_request:
        raise BusinessError(
            ErrorKind.CONFLICT, "worker_runs_scans", "Scans are run by the worker on this server."
        )
    scan = scans_repo.by_number(uow, project.id, scan_number)
    if scan is None:
        raise BusinessError(ErrorKind.NOT_FOUND, "not_found", "Scan not found.")
    if scan.status == "QUEUED":
        deadline = time.monotonic() + get_settings().scan_time_limit_seconds
        scan_workflow.run_scan(uow, scan.id, deadline=deadline)
        uow.commit()
    fresh = scans_repo.get(uow, scan.id)
    assert fresh is not None
    return scan_view(uow, fresh)


def history(
    uow: UnitOfWork, project: Project, scan_type: str | None, status: str | None
) -> list[ScanView]:
    """FR7.5 / FR7.6: newest first, filterable by type and status."""
    active_scan(uow, project.id)  # expire stale scans first
    return _views(uow, scans_repo.history(uow, project.id, status=status, scan_type=scan_type))


def current(uow: UnitOfWork, project: Project) -> ScanView | None:
    """E7.6 / E7.7: the running scan, or else the latest one."""
    scan = active_scan(uow, project.id) or latest_scan(uow, project.id)
    return scan_view(uow, scan) if scan else None


def by_number(uow: UnitOfWork, project: Project, scan_number: int) -> ScanView:
    scan = scans_repo.by_number(uow, project.id, scan_number)
    if scan is None:
        raise BusinessError(ErrorKind.NOT_FOUND, "not_found", "Scan not found.")
    return scan_view(uow, scan)


def pull_requests(uow: UnitOfWork, project: Project) -> list:
    """FR6.11: open Pull Requests whose base is the project's branch (E6.6). M6 serves them."""
    return github_connections_service.open_pull_requests(uow, project)
