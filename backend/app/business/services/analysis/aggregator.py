"""Results Aggregator (Module 13, FR17.1 to FR17.6).

Normalises analyser output into one finding format, applies severity overrides, merges
equivalent findings, gives each finding a stable identity across scans, and updates statuses:
new findings are Open, Fixed findings reported again are reopened, Ignored findings stay
Ignored, and an Open finding becomes Fixed only when this scan covered it (same source,
its file analysed by its analyser, its rule enabled, thresholds unchanged).
"""

import hashlib
from collections import Counter
from dataclasses import dataclass

from app.business.entities import Finding, Scan, ScanAnalyserCoverage, ScanFinding
from app.business.rules.catalogue import RULES_BY_ID, SEVERITIES, effective_rule
from app.business.services.analysis.base import RawFinding
from app.business.transactions import UnitOfWork
from app.persistence.repositories import findings as findings_repo
from app.persistence.repositories import scans as scans_repo


@dataclass
class Normalised:
    fingerprint: str
    rule_id: str
    category: str
    severity: str
    file_path: str
    line_start: int | None
    line_end: int | None
    message: str
    evidence: dict
    confidence: float | None
    analysers: list[str]


def fingerprint(rule_id: str, file_path: str, anchor: str, occurrence: int) -> str:
    key = f"{rule_id}\x00{file_path}\x00{anchor}\x00{occurrence}"
    return hashlib.sha256(key.encode()).hexdigest()


def normalise(results: dict[str, list[RawFinding]], rule_settings: dict) -> list[Normalised]:
    """FR17.1 / FR17.2: one entry per fingerprint, disabled rules dropped, overrides applied."""
    merged: dict[str, Normalised] = {}
    for analyser, raws in results.items():
        seen: Counter[tuple[str, str, str]] = Counter()
        for raw in sorted(raws, key=lambda r: (r.file_path, r.line_start or 0, r.rule_id)):
            if raw.rule_id not in RULES_BY_ID:
                continue
            enabled, severity = effective_rule(raw.rule_id, rule_settings)
            if not enabled:
                continue
            if raw.default_severity and not (rule_settings.get(raw.rule_id) or {}).get(
                "severity_override"
            ):
                severity = raw.default_severity
            key = (raw.rule_id, raw.file_path, raw.anchor)
            occurrence = seen[key]
            seen[key] += 1
            fp = fingerprint(raw.rule_id, raw.file_path, raw.anchor, occurrence)
            if fp in merged:
                existing = merged[fp]
                if analyser not in existing.analysers:
                    existing.analysers.append(analyser)
                    existing.evidence.setdefault("by_analyser", {})[analyser] = raw.evidence
                continue
            merged[fp] = Normalised(
                fingerprint=fp,
                rule_id=raw.rule_id,
                category=RULES_BY_ID[raw.rule_id].category,
                severity=severity,
                file_path=raw.file_path,
                line_start=raw.line_start,
                line_end=raw.line_end,
                message=raw.message,
                evidence=dict(raw.evidence),
                confidence=raw.confidence,
                analysers=[analyser],
            )
    return list(merged.values())


def _coverage_index(uow: UnitOfWork, scan_id: int) -> dict[tuple[str, str], ScanAnalyserCoverage]:
    return {(r.analyser, r.file_path): r for r in scans_repo.coverage(uow, scan_id)}


def apply(uow: UnitOfWork, scan: Scan, findings: list[Normalised], rule_settings: dict) -> dict:
    """Persist this scan's findings and update statuses. Returns the scan summary (FR17.6)."""
    existing = {
        f.fingerprint: f
        for f in findings_repo.for_context(uow, scan.project_id, scan.source_context)
    }
    reported: set[str] = set()
    new_count = reopened = 0
    for n in findings:
        reported.add(n.fingerprint)
        row = existing.get(n.fingerprint)
        is_new = row is None
        if row is None:
            row = Finding(
                project_id=scan.project_id,
                source_context=scan.source_context,
                fingerprint=n.fingerprint,
                status="OPEN",
                first_scan_id=scan.id,
            )
            new_count += 1
        elif row.status == "FIXED":  # FR17.5
            row.status = "OPEN"
            row.fixed_in_scan_id = None
            reopened += 1
        row.rule_id = n.rule_id
        row.category = n.category
        row.severity = n.severity
        row.file_path = n.file_path
        row.line_start = n.line_start
        row.line_end = n.line_end
        row.message = n.message
        row.evidence = n.evidence
        row.confidence = n.confidence
        row.analysers = n.analysers
        row.last_scan_id = scan.id
        if is_new:
            findings_repo.add(uow, row)
        else:
            findings_repo.save(uow, row)
        findings_repo.add_scan_finding(
            uow,
            ScanFinding(
                scan_id=scan.id, finding_id=row.id, severity=n.severity, evidence=n.evidence
            ),
        )

    # FR17.4: mark Open findings Fixed only where this scan had the required coverage.
    current = _coverage_index(uow, scan.id)
    previous_cache: dict[int, dict] = {}
    fixed = 0
    for fp, row in existing.items():
        if fp in reported or row.status != "OPEN":
            continue
        if not effective_rule(row.rule_id, rule_settings)[0]:
            continue  # a disabled rule never fixes a finding
        prev = previous_cache.setdefault(row.last_scan_id, _coverage_index(uow, row.last_scan_id))
        covered = False
        for analyser in row.analysers:
            cov = current.get((analyser, row.file_path))
            if cov is None or cov.coverage_status != "ANALYSED":
                continue
            before = prev.get((analyser, row.file_path))
            if before is not None and before.threshold_config_hash != cov.threshold_config_hash:
                continue  # thresholds changed since the finding was last reported
            covered = True
            break
        if covered:
            row.status = "FIXED"
            row.fixed_in_scan_id = scan.id
            findings_repo.save(uow, row)
            fixed += 1
    open_rows = [
        n
        for n in findings
        if (existing.get(n.fingerprint) is None) or existing[n.fingerprint].status == "OPEN"
    ]
    by_severity = Counter(n.severity for n in open_rows)
    by_analyser: Counter[str] = Counter()
    for n in open_rows:
        for a in n.analysers:
            by_analyser[a] += 1
    return {
        "reported": len(findings),
        "open": len(open_rows),
        "by_severity": {s: by_severity.get(s, 0) for s in SEVERITIES},
        "by_analyser": dict(by_analyser),
        "new": new_count,
        "reopened": reopened,
        "fixed": fixed,
    }
