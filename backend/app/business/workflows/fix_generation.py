"""Fix generation job, run by the worker (FR18.1 to FR18.3, FR18.9, E9.2 to E9.4, E9.19).

Each job prepares one snapshot of the scanned revision, builds the index for bounded context,
then asks the provider for one fix per suggestion. Timeouts, rate limits and temporary errors
are retried once; a rejected key or used-up quota is not retried. Every request is recorded.
"""

import logging
import time
from collections import defaultdict

from app.business.entities import FixSuggestion, LLMRequest, Project
from app.business.services.analysis.index import RepositoryIndex, build_index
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
from app.business.services.scans.targets import select_targets
from app.business.transactions import UnitOfWork
from app.persistence.llm import get_provider
from app.persistence.llm.base import AUTH_ERROR, QUOTA_EXCEEDED, LLMResponse, ProviderError
from app.persistence.repositories import findings as findings_repo
from app.persistence.repositories import fixes as fixes_repo
from app.persistence.repositories import projects as projects_repo
from app.persistence.repositories import scans as scans_repo

log = logging.getLogger(__name__)
MAX_ATTEMPTS = 2
INDEX_FAILED = "The scanned code could not be indexed for this fix. Try again."


def _live(uow: UnitOfWork, suggestion_id: int, generation: int) -> FixSuggestion | None:
    """The suggestion, read again, if this job's request is still the one wanted."""
    s = fixes_repo.get_fresh(uow, suggestion_id)
    if s is None or s.generation != generation or s.status != "GENERATING":
        return None
    return s


def _fail(uow: UnitOfWork, s: FixSuggestion, reason: str, kind: str | None = None) -> None:
    s.status = "FAILED"
    s.failure_reason = reason
    s.failure_kind = kind
    fixes_repo.save(uow, s)


def _record(
    uow: UnitOfWork,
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
    fixes_repo.add_request(uow, req)
    uow.commit()
    return req


def _generate_one(
    uow: UnitOfWork, project: Project, index: RepositoryIndex, suggestion_id: int, generation: int
) -> None:
    s = _live(uow, suggestion_id, generation)
    if s is None:
        return
    finding = findings_repo.get(uow, s.finding_id)
    provider = get_provider(s.provider)
    key = provider_keys.usable_key(uow, project.user_id, s.provider)
    if finding is None or key is None:
        _fail(
            uow,
            s,
            f"Your {provider.label} API key is not verified. Replace it in Profile and Settings.",
            "KEY_INVALID",
        )
        uow.commit()
        return
    api_key = provider_keys.api_key_for(uow, key)
    if api_key is None:
        _fail(
            uow,
            s,
            f"Your {provider.label} API key can no longer be read. Replace it.",
            "KEY_INVALID",
        )
        uow.commit()
        return
    sf = findings_repo.scan_finding(uow, s.scan_id, s.finding_id)
    try:
        ctx = fix_context.build(index, finding, sf.evidence if sf else finding.evidence)
    except fix_context.ContextError as exc:
        _fail(uow, s, str(exc))
        uow.commit()
        return
    prompt = build_prompt(ctx)
    source = index.sources[ctx.path]

    for attempt in range(1, MAX_ATTEMPTS + 1):
        started = time.monotonic()
        try:
            response = provider.generate(api_key, SYSTEM, prompt, MAX_OUTPUT_TOKENS)
        except ProviderError as exc:
            _record(uow, s, attempt, started, exc.outcome, error=exc.message)
            live = _live(uow, suggestion_id, generation)
            if live is None:
                return
            s = live
            if exc.kind == AUTH_ERROR:
                provider_keys.mark_invalid(uow, key)
                _fail(
                    uow,
                    s,
                    f"Your {provider.label} API key was rejected. "
                    "Replace it in Profile and Settings.",
                    "KEY_INVALID",
                )
                uow.commit()
                return
            if exc.kind == QUOTA_EXCEEDED:
                _fail(uow, s, exc.message, "QUOTA")
                uow.commit()
                return
            if exc.temporary and attempt < MAX_ATTEMPTS:
                continue
            _fail(uow, s, exc.message)
            uow.commit()
            return
        if response.refused:
            _record(uow, s, attempt, started, "UNUSABLE", response, "The provider declined.")
            live = _live(uow, suggestion_id, generation)
            if live is not None:
                _fail(uow, live, f"{UNUSABLE} {provider.label} declined to suggest a change.")
                uow.commit()
            return
        try:
            parsed = parse_response(response.text, ctx, source)
        except UnusableResponse as exc:
            _record(uow, s, attempt, started, "UNUSABLE", response, str(exc))
            live = _live(uow, suggestion_id, generation)
            if live is not None:
                _fail(uow, live, str(exc))
                uow.commit()
            return
        _record(uow, s, attempt, started, "SUCCESS", response)
        live = _live(uow, suggestion_id, generation)
        if live is None:
            return  # cancelled or regenerated while waiting
        live.status = "READY"
        live.diff = parsed.diff
        live.edit = parsed.edit
        live.explanation = parsed.explanation
        fixes_repo.save(uow, live)
        uow.commit()
        return


def generate(uow: UnitOfWork, jobs: list[tuple[int, int]]) -> None:
    by_scan: dict[int, list[tuple[int, int]]] = defaultdict(list)
    for sid, gen in jobs:
        s = fixes_repo.get(uow, sid)
        if s is not None:
            by_scan[s.scan_id].append((sid, gen))
    for scan_id, items in by_scan.items():
        scan = scans_repo.get(uow, scan_id)
        project = projects_repo.get(uow, scan.project_id) if scan else None
        if scan is None or project is None:
            continue
        if not is_current(uow, project, scan):
            for sid, gen in items:
                s = _live(uow, sid, gen)
                if s is not None:
                    _fail(uow, s, CANCELLED_NEW_VERSION, "CANCELLED")
            uow.commit()
            continue
        snapshot = None
        try:
            ref = scan.head_revision if project.source_type == "GITHUB" else None
            snapshot = prepare(uow, project, ref=ref)
            selection = select_targets(snapshot.root, scan.config_snapshot.get("exclusions", []))
        except SnapshotError as exc:
            if snapshot is not None:  # a target limit failed after the snapshot was made
                snapshot.cleanup()
            for sid, gen in items:
                s = _live(uow, sid, gen)
                if s is not None:
                    _fail(uow, s, f"The scanned code could not be prepared: {exc}")
            uow.commit()
            continue
        try:
            try:
                index = build_index(snapshot.root, selection.target_files)
            except Exception:  # E9.3: the cards fail with a reason and Retry, never stay Generating
                log.exception("Indexing for fix generation failed for scan %s", scan_id)
                uow.rollback()
                for sid, gen in items:
                    s = _live(uow, sid, gen)
                    if s is not None:
                        _fail(uow, s, INDEX_FAILED)
                uow.commit()
                continue
            for sid, gen in items:
                try:
                    _generate_one(uow, project, index, sid, gen)
                except Exception:  # one card's failure must not stop the others
                    log.exception("Fix generation failed for suggestion %s", sid)
                    uow.rollback()
                    s = _live(uow, sid, gen)
                    if s is not None:
                        _fail(uow, s, "An unexpected error stopped this fix. Try again.")
                        uow.commit()
        finally:
            snapshot.cleanup()
