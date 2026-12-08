"""Fix generation job, run by the worker (FR18.1 to FR18.3, FR18.9, E9.2 to E9.4, E9.19).

Each job prepares one snapshot of the scanned revision, builds the index for bounded context,
then asks the provider for one fix per suggestion. Timeouts, rate limits and temporary errors
are retried once; a rejected key or used-up quota is not retried. Every request is recorded.
"""

import logging
import time
from collections import defaultdict

from sqlalchemy.orm import Session

from app.business.services.analysis.index import build_index
from app.business.services.analysis.snapshot import SnapshotError, prepare
from app.business.services.fixes import context as fix_context
from app.business.services.fixes.fixes import CANCELLED_NEW_VERSION, is_current
from app.business.services.fixes.prompt import (
    MAX_OUTPUT_TOKENS,
    SYSTEM,
    UNUSABLE,
    UnusableResponse,
    build_prompt,
    parse_response,
)
from app.business.services.profile import provider_keys
from app.persistence.database.models import (
    Finding,
    FixSuggestion,
    LLMRequest,
    Project,
    Scan,
    ScanFinding,
)
from app.persistence.llm import get_provider
from app.persistence.llm.base import AUTH_ERROR, QUOTA_EXCEEDED, LLMResponse, ProviderError

log = logging.getLogger(__name__)
MAX_ATTEMPTS = 2


def _live(db: Session, suggestion_id: int, generation: int) -> FixSuggestion | None:
    """The suggestion, if this job's request is still the one wanted."""
    db.expire_all()
    s = db.get(FixSuggestion, suggestion_id)
    if s is None or s.generation != generation or s.status != "GENERATING":
        return None
    return s


def _fail(s: FixSuggestion, reason: str, kind: str | None = None) -> None:
    s.status = "FAILED"
    s.failure_reason = reason
    s.failure_kind = kind


def _record(
    db: Session,
    s: FixSuggestion,
    attempt: int,
    started: float,
    outcome: str,
    response: LLMResponse | None = None,
    error: str | None = None,
) -> LLMRequest:
    req = LLMRequest(
        fix_suggestion_id=s.id,
        provider=s.provider,
        model=s.model,
        attempt=attempt,
        tokens_sent=response.tokens_sent if response else None,
        tokens_received=response.tokens_received if response else None,
        response_time_ms=int((time.monotonic() - started) * 1000),
        outcome=outcome,
        error_message=error,
    )
    db.add(req)
    db.commit()
    return req


def _generate_one(db: Session, project: Project, index, suggestion_id: int, generation: int):
    s = _live(db, suggestion_id, generation)
    if s is None:
        return
    finding = db.get(Finding, s.finding_id)
    provider = get_provider(s.provider)
    key = provider_keys.usable_key(db, project.user_id, s.provider)
    if finding is None or key is None:
        _fail(
            s,
            f"Your {provider.label} API key is not verified. Replace it in Profile and Settings.",
            "KEY_INVALID",
        )
        db.commit()
        return
    api_key = provider_keys.api_key_for(db, key)
    if api_key is None:
        _fail(s, f"Your {provider.label} API key can no longer be read. Replace it.", "KEY_INVALID")
        db.commit()
        return
    sf = db.get(ScanFinding, (s.scan_id, s.finding_id))
    try:
        ctx = fix_context.build(index, finding, sf.evidence if sf else finding.evidence)
    except fix_context.ContextError as exc:
        _fail(s, str(exc))
        db.commit()
        return
    prompt = build_prompt(ctx)
    source = index.sources[ctx.path]

    for attempt in range(1, MAX_ATTEMPTS + 1):
        started = time.monotonic()
        try:
            response = provider.generate(api_key, SYSTEM, prompt, MAX_OUTPUT_TOKENS)
        except ProviderError as exc:
            _record(db, s, attempt, started, exc.outcome, error=exc.message)
            if _live(db, suggestion_id, generation) is None:
                return
            if exc.kind == AUTH_ERROR:
                provider_keys.mark_invalid(db, key)
                _fail(
                    s,
                    f"Your {provider.label} API key was rejected. "
                    "Replace it in Profile and Settings.",
                    "KEY_INVALID",
                )
                db.commit()
                return
            if exc.kind == QUOTA_EXCEEDED:
                _fail(s, exc.message, "QUOTA")
                db.commit()
                return
            if exc.temporary and attempt < MAX_ATTEMPTS:
                continue
            _fail(s, exc.message)
            db.commit()
            return
        if response.refused:
            _record(db, s, attempt, started, "UNUSABLE", response, "The provider declined.")
            if _live(db, suggestion_id, generation) is not None:
                _fail(s, f"{UNUSABLE} {provider.label} declined to suggest a change.")
                db.commit()
            return
        try:
            parsed = parse_response(response.text, ctx, source)
        except UnusableResponse as exc:
            _record(db, s, attempt, started, "UNUSABLE", response, str(exc))
            if _live(db, suggestion_id, generation) is not None:
                _fail(s, str(exc))
                db.commit()
            return
        _record(db, s, attempt, started, "SUCCESS", response)
        if _live(db, suggestion_id, generation) is None:
            return  # cancelled or regenerated while waiting
        s.status = "READY"
        s.diff = parsed.diff
        s.edit = parsed.edit
        s.explanation = parsed.explanation
        db.commit()
        return


def generate(db: Session, jobs: list[tuple[int, int]]) -> None:
    by_scan: dict[int, list[tuple[int, int]]] = defaultdict(list)
    for sid, gen in jobs:
        s = db.get(FixSuggestion, sid)
        if s is not None:
            by_scan[s.scan_id].append((sid, gen))
    for scan_id, items in by_scan.items():
        scan = db.get(Scan, scan_id)
        project = db.get(Project, scan.project_id) if scan else None
        if scan is None or project is None:
            continue
        if not is_current(db, project, scan):
            for sid, gen in items:
                s = _live(db, sid, gen)
                if s is not None:
                    _fail(s, CANCELLED_NEW_VERSION, "CANCELLED")
            db.commit()
            continue
        try:
            ref = scan.head_revision if project.source_type == "GITHUB" else None
            snapshot = prepare(db, project, scan.config_snapshot.get("exclusions", []), ref=ref)
        except SnapshotError as exc:
            for sid, gen in items:
                s = _live(db, sid, gen)
                if s is not None:
                    _fail(s, f"The scanned code could not be prepared: {exc}")
            db.commit()
            continue
        try:
            index = build_index(snapshot.root, snapshot.target_files)
            for sid, gen in items:
                try:
                    _generate_one(db, project, index, sid, gen)
                except Exception:  # one card's failure must not stop the others
                    log.exception("Fix generation failed for suggestion %s", sid)
                    db.rollback()
                    s = _live(db, sid, gen)
                    if s is not None:
                        _fail(s, "An unexpected error stopped this fix. Try again.")
                        db.commit()
        finally:
            snapshot.cleanup()
