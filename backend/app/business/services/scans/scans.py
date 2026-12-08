"""Creating and querying scans (FR6.9 to FR6.14, FR7, FR12.1)."""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.business.exceptions import BusinessError, ErrorKind
from app.business.rules.catalogue import SEVERITIES
from app.business.rules.registry import availability, get_analyser
from app.business.workflows.scan import architecture_of
from app.core.config import get_settings
from app.persistence.database.models import AnalyserRun, Finding, GitHubConnection, Project, Scan
from app.persistence.database.models.scan import ACTIVE_SCAN_STATUSES
from app.persistence.github import client as github
from app.persistence.repositories import github_connections

# Tests replace this to run the job inline instead of through Redis.
_enqueue = None


def enqueue(scan_id: int) -> None:
    if _enqueue is not None:
        _enqueue(scan_id)
        return
    from app.workers.tasks.jobs import run_scan_task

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


def require_github_repository(db: Session, project: Project) -> tuple[GitHubConnection, str]:
    """FR3.11: a GitHub project is scanned only while the user's installation is valid and
    still grants its repository. Returns the connection and the repository's current name."""
    conn = github_connections.for_user(db, project.user_id)
    if conn is None or conn.status != "CONNECTED":
        raise BusinessError(ErrorKind.CONFLICT, "github_invalid", "GitHub authorization required.")
    try:
        repo = github.ensure_repository(
            conn.installation_id, project.github_repo_full_name or "", project.github_repo_id
        )
    except github.GitHubError as exc:
        if exc.auth_failed:
            conn.status = "INVALID"
            db.commit()
        raise github.api_error(exc) from exc
    return conn, repo.full_name


def resolve_diff(
    db: Session,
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
    conn, repo = require_github_repository(db, project)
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
            return DiffTarget("REVISIONS", base, head, base_sha, head_sha)
    except github.GitHubError as exc:
        if exc.auth_failed:
            conn.status = "INVALID"
            db.commit()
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
    db: Session, project: Project, analysers: list[str], diff: DiffTarget | None = None
) -> Scan:
    # Lock the project row so two requests cannot both start a scan (one active scan).
    db.execute(select(Project.id).where(Project.id == project.id).with_for_update())
    if active_scan(db, project.id):
        raise BusinessError(
            ErrorKind.CONFLICT, "scan_running", "A scan is already running for this project."
        )
    config = project.configuration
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
    number = (
        db.scalar(select(func.max(Scan.scan_number)).where(Scan.project_id == project.id)) or 0
    ) + 1
    from app.business.rules.catalogue import ANALYSERS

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
            "architecture": architecture_of(db, project),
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
