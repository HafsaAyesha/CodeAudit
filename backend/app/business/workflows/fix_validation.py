"""Fix validation job, run by the worker (FR9.9 to FR9.12, FR18.4, FR18.5, E9.9 to E9.12).

The selected fixes are applied together to a temporary copy of the scanned revision. The
analysers, rules and thresholds recorded for the scan then re-check the changed files, with
the whole repository indexed as context, as in diff-aware scans. The same files are checked
before the change too, so only findings the fixes introduce count as new. Nothing in the
repository is executed.
"""

import logging
import time
from collections import defaultdict
from datetime import UTC, datetime

from sqlalchemy.orm import Session

from app.business.rules.catalogue import RULES_BY_ID
from app.business.rules.registry import get_analyser
from app.business.services.analysis.aggregator import Normalised, normalise
from app.business.services.analysis.base import AnalysisContext
from app.business.services.analysis.index import RepositoryIndex, build_index
from app.business.services.analysis.snapshot import SnapshotError, prepare
from app.business.services.fixes.apply import ApplyError, FileChange, apply_to_file
from app.business.services.fixes.fixes import is_current
from app.persistence.database.models import (
    Finding,
    FixSuggestion,
    Project,
    Scan,
    Validation,
    ValidationFix,
)

log = logging.getLogger(__name__)
CANCELLED = "Cancelled because a new version was uploaded."
TIMED_OUT = "Validation exceeded the 30-minute limit. No fix was approved."


class ValidationTimeout(Exception):
    pass


class AnalyserFailed(Exception):
    pass


def _now() -> datetime:
    return datetime.now(UTC)


def _stage(db: Session, v: Validation, stage: str) -> None:
    v.current_stage = stage
    db.commit()


def fail(db: Session, validation_id: int, reason: str) -> None:
    """E9.12: the whole run fails; verdicts not yet given stay empty and nothing is approved."""
    db.rollback()
    v = db.get(Validation, validation_id)
    if v is None:
        return
    v.status = "FAILED"
    v.failure_reason = reason
    v.finished_at = _now()
    for vf in v.fixes:
        if vf.verdict is None:
            vf.verdict = "VALIDATION_FAILED"
            vf.verdict_reason = reason
    db.commit()


def _analyse(root, index: RepositoryIndex, targets: list[str], scan: Scan) -> list[Normalised]:
    config = scan.config_snapshot
    ctx = AnalysisContext(
        root=root,
        index=index,
        target_files=[t for t in targets if t in index.by_path],
        rule_settings=config["rule_settings"],
        thresholds=config["thresholds"],
        architecture=config["architecture"],
    )
    results = {}
    for name in scan.selected_analysers:
        analyser = get_analyser(name)
        if analyser is None:
            raise AnalyserFailed(f"{name} is not installed on this server")
        try:
            results[name] = analyser.run(ctx).findings
        except Exception as exc:
            log.exception("Analyser %s failed during validation", name)
            raise AnalyserFailed(f"{name} failed: {exc}") from exc
    return [n for n in normalise(results, config["rule_settings"]) if n.file_path in targets]


def _verdict(vf: ValidationFix, reason: str | None) -> None:
    vf.verdict = "VALIDATION_FAILED" if reason else "PASSED"
    vf.verdict_reason = reason


def run_validation(db: Session, validation_id: int, deadline: float | None = None) -> None:
    v = db.get(Validation, validation_id)
    if v is None or v.status != "QUEUED":
        return

    def check_time() -> None:
        if deadline is not None and time.monotonic() > deadline:
            raise ValidationTimeout

    scan = db.get(Scan, v.scan_id)
    project = db.get(Project, v.project_id)
    if scan is None or project is None:
        fail(db, validation_id, "The scan of these fixes no longer exists.")
        return
    v.status = "RUNNING"
    v.started_at = _now()
    _stage(db, v, "PREPARING")
    if not is_current(db, project, scan):
        fail(db, validation_id, CANCELLED)
        return
    snapshot = None
    try:
        try:
            ref = scan.head_revision if project.source_type == "GITHUB" else None
            snapshot = prepare(db, project, scan.config_snapshot.get("exclusions", []), ref=ref)
        except SnapshotError as exc:
            fail(db, validation_id, f"The scanned code could not be prepared: {exc}")
            return
        check_time()

        _stage(db, v, "APPLYING")
        by_id = {vf.fix_suggestion_id: vf for vf in v.fixes}
        suggestions = {s.id: s for s in (db.get(FixSuggestion, i) for i in by_id) if s}
        by_file: dict[str, list[tuple[int, dict]]] = defaultdict(list)
        for sid, s in suggestions.items():
            if s.status != "READY" or not s.edit:
                _verdict(by_id[sid], "This fix is no longer ready to validate.")
                continue
            by_file[s.edit["file"]].append((sid, s.edit))
        changes: dict[str, FileChange] = {}
        for path, fixes in by_file.items():
            full = snapshot.root / path
            if not full.is_file() or full.is_symlink():
                for sid, _ in fixes:
                    _verdict(by_id[sid], "The fix could not be applied to the scanned code.")
                continue
            source = full.read_text(encoding="utf-8-sig")
            # E9.10: a fix that cannot be applied fails alone; the others in the file go on.
            usable = []
            for sid, edit in fixes:
                try:
                    apply_to_file(path, source, [(sid, edit)])
                    usable.append((sid, edit))
                except ApplyError as exc:
                    _verdict(by_id[sid], str(exc))
            if not usable:
                continue
            try:
                changes[path] = apply_to_file(path, source, usable)
            except ApplyError as exc:
                for sid, _ in usable:
                    _verdict(by_id[sid], str(exc))
        db.commit()
        check_time()

        _stage(db, v, "ANALYSING")
        if changes:
            targets = sorted(changes)
            before_index = build_index(snapshot.root, snapshot.target_files)
            before = {n.fingerprint for n in _analyse(snapshot.root, before_index, targets, scan)}
            check_time()
            for path, change in changes.items():
                (snapshot.root / path).write_text(change.after, encoding="utf-8")
            after_index = build_index(snapshot.root, snapshot.target_files)
            after = _analyse(snapshot.root, after_index, targets, scan)
            check_time()
            after_fps = {n.fingerprint for n in after}

            new_by_fix: dict[int, list[dict]] = defaultdict(list)
            for n in after:
                if n.fingerprint in before:
                    continue
                change = changes[n.file_path]
                entry = {
                    "rule_id": n.rule_id,
                    "rule_name": RULES_BY_ID[n.rule_id].name,
                    "severity": n.severity,
                    "file": n.file_path,
                    "line": n.line_start,
                    "message": n.message,
                }
                owners = change.owners(n.line_start)
                if not owners and n.line_end:
                    owners = change.owners(n.line_end)
                # FR9.12: a new finding that cannot be attributed fails every fix in its file.
                for fid in owners or list(change.ranges):
                    new_by_fix[fid].append(entry)
            for change in changes.values():
                for fid in change.ranges:
                    vf = by_id[fid]
                    finding = db.get(Finding, suggestions[fid].finding_id)
                    resolved = finding is not None and finding.fingerprint not in after_fps
                    vf.target_resolved = resolved
                    vf.new_findings = new_by_fix.get(fid, [])
                    reasons = []
                    if not resolved:
                        reasons.append("Target finding still reported")
                    if vf.new_findings:
                        k = len(vf.new_findings)
                        reasons.append(f"{k} new finding{'s' if k > 1 else ''} in the changed code")
                    _verdict(vf, "; ".join(reasons) or None)
        for vf in v.fixes:
            if vf.verdict is None:
                _verdict(vf, "The fix could not be checked.")
        v.status = "COMPLETED"
        v.current_stage = "DONE"
        v.finished_at = _now()
        db.commit()
    except AnalyserFailed as exc:
        fail(db, validation_id, f"The analysis checks could not run: {exc}")
    except ValidationTimeout:
        fail(db, validation_id, TIMED_OUT)
    finally:
        if snapshot is not None:
            snapshot.cleanup()
