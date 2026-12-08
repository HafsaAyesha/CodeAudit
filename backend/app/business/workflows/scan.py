"""Scan Orchestrator and Job Manager (Module 7, FR12).

Runs in the Celery worker. Moves a scan through Preparing Snapshot -> Indexing -> Analysing
-> Aggregating and ends it as Completed, Completed with Warnings or Failed (Figure 3.19).
Findings are written only in the final step, in one transaction, so a scan that fails or
times out never changes finding statuses (FR12.7).
"""

import logging
import time
from datetime import UTC, datetime

from sqlalchemy.orm import Session

from app.business.rules.registry import get_analyser
from app.business.services.analysis import aggregator, pr_comments
from app.business.services.analysis.base import AnalysisContext, config_hash
from app.business.services.analysis.index import build_index
from app.business.services.analysis.snapshot import Snapshot, SnapshotError, prepare
from app.persistence.database.models import ArchitectureLayer, LayerDependency, Project, Scan
from app.persistence.database.models.scan import ScanAnalyserCoverage
from app.persistence.github import client as github
from app.persistence.repositories import github_connections

log = logging.getLogger(__name__)


class ScanTimeout(Exception):
    pass


def _now() -> datetime:
    return datetime.now(UTC)


def _stage(db: Session, scan: Scan, stage: str) -> None:
    scan.current_stage = stage
    db.commit()


def _fail(db: Session, scan: Scan, reason: str) -> None:
    db.rollback()
    scan = db.get(Scan, scan.id)
    if scan is None:
        return
    scan.status = "FAILED"
    scan.failure_reason = reason
    scan.finished_at = _now()
    for run in scan.analyser_runs:
        if run.status == "RUNNING":
            run.status = "FAILED"
            run.error_message = reason
    db.commit()


def architecture_of(db: Session, project: Project) -> dict:
    layers = db.query(ArchitectureLayer).filter_by(project_id=project.id).all()
    names = {layer.id: layer.name for layer in layers}
    deps = (
        db.query(LayerDependency).filter(LayerDependency.from_layer_id.in_(names)).all()
        if names
        else []
    )
    return {
        "layers": [{"name": layer.name, "paths": layer.paths} for layer in layers],
        "allowed": [[names[d.from_layer_id], names[d.to_layer_id]] for d in deps],
    }


def _changed_files(db: Session, project: Project, scan: Scan) -> dict[str, github.ChangedFile]:
    conn = github_connections.for_user(db, project.user_id)
    if conn is None or conn.status != "CONNECTED":
        raise SnapshotError("GitHub authorization required.")
    try:
        files = github.compare(
            conn.installation_id,
            project.github_repo_full_name or "",
            scan.base_revision or "",
            scan.head_revision or "",
        )
    except github.GitHubError as exc:
        if exc.auth_failed:
            conn.status = "INVALID"
            db.commit()
        raise SnapshotError(f"GitHub error: {exc}") from exc
    return {f.path: f for f in files if f.status != "removed" and f.path.endswith(".py")}


def run_scan(db: Session, scan_id: int, deadline: float | None = None) -> None:
    scan = db.get(Scan, scan_id)
    if scan is None or scan.status != "QUEUED":
        return
    project = db.get(Project, scan.project_id)
    if project is None:
        return
    config = scan.config_snapshot
    scan.status = "RUNNING"
    scan.started_at = _now()
    db.commit()

    def check_time() -> None:
        if deadline is not None and time.monotonic() > deadline:
            raise ScanTimeout

    snapshot: Snapshot | None = None
    try:
        _stage(db, scan, "PREPARING_SNAPSHOT")
        diff = config.get("diff")
        changed: dict[str, github.ChangedFile] | None = None
        try:
            ref = scan.head_revision if diff else None
            snapshot = prepare(db, project, config["exclusions"], ref=ref)
            if diff:
                changed = _changed_files(db, project, scan)
        except SnapshotError as exc:
            _fail(db, scan, str(exc))
            return
        scan.head_revision = snapshot.revision
        check_time()

        _stage(db, scan, "INDEXING")
        index = build_index(snapshot.root, snapshot.target_files)
        warnings: list[dict] = [
            {
                "type": "PARSE_FAILED",
                "file": f.path,
                "message": f"{f.path} could not be parsed ({f.message}).",
            }
            for f in index.parse_failures
        ]
        if not index.by_path:
            scan.warnings = warnings
            _fail(db, scan, "No Python file could be parsed.")
            return
        check_time()

        _stage(db, scan, "ANALYSING")
        targets = [p for p in snapshot.target_files if p in index.by_path]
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
            target_files=targets,
            rule_settings=config["rule_settings"],
            thresholds=config["thresholds"],
            architecture=config["architecture"],
        )
        rule_hash = config_hash(config["rule_settings"])
        results = {}
        failed = 0
        for run in scan.analyser_runs:
            analyser = get_analyser(run.analyser)
            run.status = "RUNNING"
            db.commit()
            started = time.monotonic()
            try:
                if analyser is None:
                    raise RuntimeError("analyser is not installed on this server")
                result = analyser.run(ctx)
            except ScanTimeout:
                raise
            except Exception as exc:  # FR12.6: record and carry on with the others
                log.exception("Analyser %s failed on scan %s", run.analyser, scan.id)
                run.status = "FAILED"
                run.error_message = str(exc)[:500] or type(exc).__name__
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
                db.commit()
                check_time()
                continue
            run.status = "DONE"
            run.duration_ms = int((time.monotonic() - started) * 1000)
            results[run.analyser] = result.findings
            threshold_hash = config_hash(
                config["thresholds"] if run.analyser == "SE_STANDARDS" else None
            )
            covered = set(result.covered_files)
            for path in ctx.target_files:
                db.add(
                    ScanAnalyserCoverage(
                        scan_id=scan.id,
                        analyser=run.analyser,
                        file_path=path,
                        coverage_status="ANALYSED" if path in covered else "SKIPPED",
                        rule_config_hash=rule_hash,
                        threshold_config_hash=threshold_hash,
                    )
                )
            for failure in index.parse_failures:
                db.add(
                    ScanAnalyserCoverage(
                        scan_id=scan.id,
                        analyser=run.analyser,
                        file_path=failure.path,
                        coverage_status="PARSE_FAILED",
                    )
                )
            db.commit()
            check_time()

        if failed == len(scan.analyser_runs):
            scan.warnings = warnings
            _fail(db, scan, "Every selected analyser failed.")
            return

        _stage(db, scan, "AGGREGATING")
        normalised = aggregator.normalise(results, config["rule_settings"])
        summary = aggregator.apply(db, scan, normalised, config["rule_settings"])
        summary["parsed_files"] = len(index.by_path)
        summary["unparsable_files"] = len(index.parse_failures)
        scan.summary = summary
        db.commit()  # findings are saved before anything is posted to GitHub
        if diff and diff.get("pr_comments") and changed is not None:
            posted, failed = pr_comments.post(db, project, scan, changed)
            scan.summary = {**summary, "pr_comments_posted": posted}
            if failed:
                warnings.append(
                    {
                        "type": "PR_COMMENTS_FAILED",
                        "message": f"{failed} PR comment{'s' if failed != 1 else ''} could not "
                        f"be posted to #{scan.pr_number}.",
                    }
                )
        scan.warnings = warnings
        scan.status = "COMPLETED_WITH_WARNINGS" if warnings else "COMPLETED"
        scan.current_stage = None
        scan.finished_at = _now()
        db.commit()
    except ScanTimeout:
        _fail(db, scan, "Exceeded the 30-minute limit.")
    except Exception as exc:
        log.exception("Scan %s crashed", scan_id)
        _fail(db, scan, f"Internal error: {type(exc).__name__}")
    finally:
        if snapshot is not None:
            snapshot.cleanup()
