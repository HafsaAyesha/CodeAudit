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
from pathlib import Path

from app.business.entities import Scan, Validation, ValidationFix
from app.business.rules.catalogue import RULES_BY_ID
from app.business.rules.registry import get_analyser
from app.business.services.analysis import redaction
from app.business.services.analysis.aggregator import Normalised, normalise
from app.business.services.analysis.base import AnalysisContext
from app.business.services.analysis.index import RepositoryIndex, build_index
from app.business.services.analysis.snapshot import SnapshotError, prepare
from app.business.services.fixes.apply import ApplyError, FileChange, apply_to_file
from app.business.services.fixes.fixes import is_current
from app.business.services.scans.targets import select_targets
from app.business.transactions import UnitOfWork
from app.core.config import get_settings, time_limit_text
from app.persistence.filesystem import workspace as fs
from app.persistence.github import client as github
from app.persistence.repositories import findings as findings_repo
from app.persistence.repositories import fixes as fixes_repo
from app.persistence.repositories import projects as projects_repo
from app.persistence.repositories import scans as scans_repo
from app.persistence.repositories import validations as validations_repo
from app.persistence.static_tools.runner import ToolError

log = logging.getLogger(__name__)
CANCELLED = "Cancelled because a new version was uploaded."
TIMED_OUT = (
    f"Validation exceeded the {time_limit_text(get_settings().scan_time_limit_seconds)} limit. "
    "No fix was approved."
)


class ValidationTimeout(Exception):
    pass


class AnalyserFailed(Exception):
    pass


def _now() -> datetime:
    return datetime.now(UTC)


def _stage(uow: UnitOfWork, v: Validation, stage: str) -> None:
    v.current_stage = stage
    validations_repo.save(uow, v)
    uow.commit()


def _save_verdicts(uow: UnitOfWork, fixes: list[ValidationFix]) -> None:
    for vf in fixes:
        validations_repo.save_fix(uow, vf)


def crashed(uow: UnitOfWork, validation_id: int, exc: BaseException) -> None:
    """An unexpected failure of the whole run. The log keeps the stack and the exception type
    but not its message, which may quote source code; the stored reason names only the type."""
    log.error(
        "Validation %s crashed: %s%s",
        validation_id,
        redaction.mask_strings(str(exc)),
        redaction.frames(exc),
    )
    fail(uow, validation_id, f"Internal error: {type(exc).__name__}")


def fail(uow: UnitOfWork, validation_id: int, reason: str) -> None:
    """E9.12: the whole run fails; verdicts not yet given stay empty and nothing is approved."""
    uow.rollback()
    v = validations_repo.get(uow, validation_id)
    if v is None:
        return
    v.status = "FAILED"
    v.failure_reason = reason
    v.finished_at = _now()
    validations_repo.save(uow, v)
    for vf in validations_repo.fixes(uow, validation_id):
        if vf.verdict is None:
            vf.verdict = "VALIDATION_FAILED"
            vf.verdict_reason = reason
            validations_repo.save_fix(uow, vf)
    uow.commit()


def _analyse(
    root: Path, index: RepositoryIndex, targets: list[str], scan: Scan
) -> list[Normalised]:
    config = scan.config_snapshot
    ctx = AnalysisContext(
        root=root,
        index=index,
        target_files=tuple(t for t in targets if t in index.by_path),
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
            message = redaction.redact_text(index, str(exc))
            log.error(
                "Analyser %s failed during validation: %s%s",
                name,
                message,
                "" if isinstance(exc, ToolError) else redaction.frames(exc),
            )
            raise AnalyserFailed(f"{name} failed: {message}") from exc
    redaction.redact(index, results)
    return [n for n in normalise(results, config["rule_settings"]) if n.file_path in targets]


def _verdict(vf: ValidationFix, reason: str | None) -> None:
    vf.verdict = "VALIDATION_FAILED" if reason else "PASSED"
    vf.verdict_reason = reason


def run_validation(uow: UnitOfWork, validation_id: int, deadline: float | None = None) -> None:
    """Run a queued validation. GitHub calls never wait past the job deadline (FR10.6)."""
    with github.deadline(deadline):
        _run_validation(uow, validation_id, deadline)


def _run_validation(uow: UnitOfWork, validation_id: int, deadline: float | None) -> None:
    v = validations_repo.get(uow, validation_id)
    if v is None or v.status != "QUEUED":
        return

    def check_time() -> None:
        if deadline is not None and time.monotonic() > deadline:
            raise ValidationTimeout

    scan = scans_repo.get(uow, v.scan_id)
    project = projects_repo.get(uow, v.project_id)
    if scan is None or project is None:
        fail(uow, validation_id, "The scan of these fixes no longer exists.")
        return
    v.status = "RUNNING"
    v.started_at = _now()
    _stage(uow, v, "PREPARING")
    if not is_current(uow, project, scan):
        fail(uow, validation_id, CANCELLED)
        return
    snapshot = None
    try:
        try:
            ref = scan.head_revision if project.source_type == "GITHUB" else None
            snapshot = prepare(uow, project, ref=ref)
            selection = select_targets(snapshot.root, scan.config_snapshot.get("exclusions", []))
        except SnapshotError as exc:
            fail(uow, validation_id, f"The scanned code could not be prepared: {exc}")
            return
        check_time()

        _stage(uow, v, "APPLYING")
        verdicts = validations_repo.fixes(uow, validation_id)
        by_id = {vf.fix_suggestion_id: vf for vf in verdicts}
        suggestions = {s.id: s for s in (fixes_repo.get(uow, i) for i in by_id) if s}
        by_file: dict[str, list[tuple[int, dict]]] = defaultdict(list)
        for sid, s in suggestions.items():
            if s.status != "READY" or not s.edit:
                _verdict(by_id[sid], "This fix is no longer ready to validate.")
                continue
            by_file[s.edit["file"]].append((sid, s.edit))
        changes: dict[str, FileChange] = {}
        for path, fixes in by_file.items():
            full = snapshot.root / path
            if not fs.is_regular_file(full):
                for sid, _ in fixes:
                    _verdict(by_id[sid], "The fix could not be applied to the scanned code.")
                continue
            source = fs.read_source(full)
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
        _save_verdicts(uow, verdicts)
        uow.commit()
        check_time()

        _stage(uow, v, "ANALYSING")
        if changes:
            targets = sorted(changes)
            before_index = build_index(snapshot.root, selection.target_files)
            before = {n.fingerprint for n in _analyse(snapshot.root, before_index, targets, scan)}
            check_time()
            for path, change in changes.items():
                fs.write_text(snapshot.root / path, change.after)
            after_index = build_index(snapshot.root, selection.target_files)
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
                    finding = findings_repo.get(uow, suggestions[fid].finding_id)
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
        for vf in verdicts:
            if vf.verdict is None:
                _verdict(vf, "The fix could not be checked.")
        _save_verdicts(uow, verdicts)
        v.status = "COMPLETED"
        v.current_stage = "DONE"
        v.finished_at = _now()
        validations_repo.save(uow, v)
        uow.commit()
    except AnalyserFailed as exc:
        fail(uow, validation_id, f"The analysis checks could not run: {exc}")
    except ValidationTimeout:
        fail(uow, validation_id, TIMED_OUT)
    finally:
        if snapshot is not None:
            snapshot.cleanup()
