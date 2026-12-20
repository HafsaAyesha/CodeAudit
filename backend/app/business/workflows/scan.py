"""Scan Orchestrator and Job Manager (Module 7, FR12).

Runs in the Celery worker. Moves a scan through Preparing Snapshot -> Indexing -> Analysing
-> Aggregating and ends it as Completed, Completed with Warnings or Failed (Figure 3.19).
Findings are written only in the final step, in one transaction, so a scan that fails or
times out never changes finding statuses (FR12.7).
"""

import logging
import time
from datetime import UTC, datetime

from app.business.entities import Project, Scan, ScanAnalyserCoverage
from app.business.rules.registry import get_analyser
from app.business.services.analysis import aggregator, pr_comments, redaction, saved_index
from app.business.services.analysis.base import AnalysisContext, config_hash
from app.business.services.analysis.exclusions import is_excluded
from app.business.services.analysis.index import build_index
from app.business.services.analysis.snapshot import Snapshot, SnapshotError, prepare
from app.business.services.repositories import changes as changes_service
from app.business.services.scans.targets import select_targets
from app.business.transactions import UnitOfWork
from app.core.config import get_settings, time_limit_text
from app.persistence.github import client as github
from app.persistence.repositories import projects as projects_repo
from app.persistence.repositories import scans as scans_repo
from app.persistence.static_tools.runner import ToolError

log = logging.getLogger(__name__)


TIMED_OUT = f"Exceeded the {time_limit_text(get_settings().scan_time_limit_seconds)} limit."


class ScanTimeout(Exception):
    pass


def _comments_skipped_warning(skipped: list, pr_number: int | None) -> dict:
    """Findings in changed files for which GitHub sent no line-level diff: their changed lines
    are unknown, so they are not posted (FR17.8). This says why; findings are unchanged."""
    paths = sorted({f.file_path for f in skipped})
    shown = ", ".join(paths[:3]) + (f" and {len(paths) - 3} more" if len(paths) > 3 else "")
    n = len(skipped)
    return {
        "type": "PR_COMMENTS_SKIPPED",
        "message": f"{n} finding{'s' if n != 1 else ''} not posted to #{pr_number}: GitHub "
        f"sent no line-level changes for {shown}.",
    }


def _now() -> datetime:
    return datetime.now(UTC)


def _stage(uow: UnitOfWork, scan: Scan, stage: str) -> None:
    scan.current_stage = stage
    scans_repo.save(uow, scan)
    uow.commit()


def fail(uow: UnitOfWork, scan_id: int, reason: str, warnings: list | None = None) -> None:
    """End the scan as Failed. Anything not yet committed (such as findings) is discarded."""
    uow.rollback()
    scan = scans_repo.get(uow, scan_id)
    if scan is None:
        return
    scan.status = "FAILED"
    scan.failure_reason = reason
    scan.finished_at = _now()
    if warnings is not None:
        scan.warnings = warnings
    scans_repo.save(uow, scan)
    for run in scans_repo.runs(uow, scan_id):
        if run.status == "RUNNING":
            run.status = "FAILED"
            run.error_message = reason
            scans_repo.save_run(uow, run)
    uow.commit()


# Statuses whose (new) path holds code to analyse. Removed files and the old path of a
# rename are in the change set for M5, never analysis targets.
ANALYSED_STATUSES = ("added", "modified", "renamed")


def _analysis_targets(
    changes: list[github.ChangedFile], exclusions: list[str]
) -> dict[str, github.ChangedFile]:
    """M7 decides what is analysed: added, modified and renamed Python files whose (new) path
    is not excluded. Keyed by path, as PR comments (M13) look them up."""
    return {
        c.path: c
        for c in changes
        if c.status in ANALYSED_STATUSES
        and c.path.endswith(".py")
        and not is_excluded(c.path, exclusions)
    }


def _save_index(
    uow: UnitOfWork,
    project: Project,
    index,
    revision: str,
    exclusions: list[str],
    expected_path: str | None,
) -> None:
    """Save a completed full scan's index (SDS 3.5). A failed save never fails the scan; the
    next diff-aware scan then builds the index in full."""
    try:
        saved_index.save(uow, project.id, index, revision, exclusions, expected_path)
    except Exception as exc:
        uow.rollback()
        log.warning("Saving the index of project %s failed: %s", project.id, type(exc).__name__)


def run_scan(uow: UnitOfWork, scan_id: int, deadline: float | None = None) -> None:
    """Run a queued scan. GitHub calls never wait past the job deadline (FR10.6, FR12.7)."""
    with github.deadline(deadline):
        _run_scan(uow, scan_id, deadline)


def _run_scan(uow: UnitOfWork, scan_id: int, deadline: float | None) -> None:
    scan = scans_repo.get(uow, scan_id)
    if scan is None or scan.status != "QUEUED":
        return
    project = projects_repo.get(uow, scan.project_id)
    if project is None:
        return
    index_path_at_start = project.index_path  # compare-and-set guard for saving the index
    config = scan.config_snapshot
    started = _now()
    if not scans_repo.claim(uow, scan.id, started):  # another runner started it first
        uow.rollback()
        return
    scan.status = "RUNNING"
    scan.started_at = started
    uow.commit()

    def check_time() -> None:
        if deadline is not None and time.monotonic() > deadline:
            raise ScanTimeout

    snapshot: Snapshot | None = None
    try:
        _stage(uow, scan, "PREPARING_SNAPSHOT")
        diff = config.get("diff")
        changed: dict[str, github.ChangedFile] | None = None
        try:
            ref = scan.head_revision if diff else None
            snapshot = prepare(uow, project, ref=ref)
            selection = select_targets(snapshot.root, config["exclusions"])
            if diff:
                changes = changes_service.changed_files(
                    uow,
                    project,
                    scan.base_revision or "",
                    scan.head_revision or "",
                    config["exclusions"],
                )
                changed = _analysis_targets(changes, config["exclusions"])
        except SnapshotError as exc:
            fail(uow, scan.id, str(exc))
            return
        scan.head_revision = snapshot.revision
        scans_repo.save(uow, scan)
        check_time()

        _stage(uow, scan, "INDEXING")
        saved = None
        if changed is not None:
            # FR11.4: reuse the saved index when it was built from this scan's base revision
            # with the same exclusions; otherwise build it in full.
            saved = saved_index.load(uow, project, scan.base_revision, config["exclusions"])
        index = build_index(
            snapshot.root,
            selection.target_files,
            saved=saved,
            changed=set(changed or ()),
            revision=snapshot.revision,
            exclusions_hash=saved_index.exclusions_hash(config["exclusions"]),
            check=check_time,  # the 30-minute limit also applies while indexing
        )
        warnings: list[dict] = [
            {
                "type": "PARSE_FAILED",
                "file": f.path,
                "message": f"{f.path} could not be parsed ({f.message}).",
                "line": f.line,
                "category": f.category,
            }
            for f in index.parse_failures
        ]
        if not index.by_path:
            fail(uow, scan.id, "No Python file could be parsed.", warnings)
            return
        check_time()

        _stage(uow, scan, "ANALYSING")
        targets = [p for p in selection.target_files if p in index.by_path]
        if changed is not None:
            # FR6.13: only changed Python files are analysed; the index keeps the whole
            # repository as context (imports, duplicates, unused code).
            targets = [p for p in targets if p in changed]
            scan.changed_file_count = len(targets)
            if not targets:
                warnings.append(
                    {"type": "NO_CHANGED_FILES", "message": "No changed Python files to analyse."}
                )
        ctx = AnalysisContext(
            root=snapshot.root,
            index=index,
            target_files=tuple(targets),  # one immutable list shared by every analyser
            rule_settings=config["rule_settings"],
            thresholds=config["thresholds"],
            architecture=config["architecture"],
            deadline=deadline,
        )
        rule_hash = config_hash(config["rule_settings"])
        results = {}
        failed = 0
        runs = scans_repo.runs(uow, scan.id)
        for run in runs:
            analyser = get_analyser(run.analyser)
            run.status = "RUNNING"
            scans_repo.save_run(uow, run)
            scans_repo.save(uow, scan)
            uow.commit()
            started = time.monotonic()
            try:
                if analyser is None:
                    raise RuntimeError("analyser is not installed on this server")
                result = analyser.run(ctx)
            except ScanTimeout:
                raise
            except Exception as exc:  # FR12.6: record and carry on with the others
                # Tool output can quote source code, so string literals are masked before the
                # message is logged, stored or shown.
                message = redaction.redact_text(index, str(exc))
                # The traceback is logged without the exception's own text, which may quote
                # source code that the redaction boundary has not seen.
                log.error(
                    "Analyser %s failed on scan %s: %s%s",
                    run.analyser,
                    scan.id,
                    message,
                    "" if isinstance(exc, ToolError) else redaction.frames(exc),
                )
                run.status = "FAILED"
                run.error_message = message[:500] or type(exc).__name__
                run.duration_ms = int((time.monotonic() - started) * 1000)
                failed += 1
                warnings.append(
                    {
                        "type": "ANALYSER_FAILED",
                        "analyser": run.analyser,
                        "message": f"{run.analyser} failed: {run.error_message}. "
                        "Its findings will not be marked Fixed in this scan.",
                    }
                )
                scans_repo.save_run(uow, run)
                uow.commit()
                check_time()
                continue
            run.status = "DONE"
            run.duration_ms = int((time.monotonic() - started) * 1000)
            results[run.analyser] = result.findings
            threshold_hash = config_hash(
                config["thresholds"] if run.analyser == "SE_STANDARDS" else None
            )
            covered = set(result.covered_files)
            coverage = [
                ScanAnalyserCoverage(
                    scan_id=scan.id,
                    analyser=run.analyser,
                    file_path=path,
                    coverage_status="ANALYSED" if path in covered else "SKIPPED",
                    rule_config_hash=rule_hash,
                    threshold_config_hash=threshold_hash,
                )
                for path in ctx.target_files
            ] + [
                ScanAnalyserCoverage(
                    scan_id=scan.id,
                    analyser=run.analyser,
                    file_path=failure.path,
                    coverage_status="PARSE_FAILED",
                )
                for failure in index.parse_failures
            ]
            scans_repo.save_run(uow, run)
            scans_repo.add_coverage(uow, coverage)
            uow.commit()
            check_time()

        if failed == len(runs):
            fail(uow, scan.id, "Every selected analyser failed.", warnings)
            return

        _stage(uow, scan, "AGGREGATING")
        redaction.redact(index, results)  # before fingerprints, storage, export or GitHub
        normalised = aggregator.normalise(results, config["rule_settings"])
        summary = aggregator.apply(uow, scan, normalised, config["rule_settings"])
        summary["parsed_files"] = len(index.by_path)
        summary["unparsable_files"] = len(index.parse_failures)
        scan.summary = summary
        scans_repo.save(uow, scan)
        uow.commit()  # findings are saved before anything is posted to GitHub
        if diff and diff.get("pr_comments") and changed is not None:
            posted, failed, skipped = pr_comments.post(uow, project, scan, changed)
            scan.summary = {**summary, "pr_comments_posted": posted}
            if failed:
                warnings.append(
                    {
                        "type": "PR_COMMENTS_FAILED",
                        "message": f"{failed} PR comment{'s' if failed != 1 else ''} could not "
                        f"be posted to #{scan.pr_number}.",
                    }
                )
            if skipped:
                warnings.append(_comments_skipped_warning(skipped, scan.pr_number))
        scan.warnings = warnings
        scan.status = "COMPLETED_WITH_WARNINGS" if warnings else "COMPLETED"
        scan.current_stage = None
        scan.finished_at = _now()
        scans_repo.save(uow, scan)
        uow.commit()
        if changed is None:  # only a completed full scan describes the project's revision
            _save_index(
                uow, project, index, snapshot.revision, config["exclusions"], index_path_at_start
            )
    except ScanTimeout:
        fail(uow, scan.id, TIMED_OUT)
    except Exception as exc:
        log.error(
            "Scan %s crashed: %s%s",
            scan_id,
            redaction.mask_strings(str(exc)),
            redaction.frames(exc),
        )
        fail(uow, scan.id, f"Internal error: {type(exc).__name__}")
    finally:
        if snapshot is not None:
            snapshot.cleanup()
