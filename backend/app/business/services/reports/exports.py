"""Findings exports and reports in CSV or JSON (FR8.9 to FR8.11, SI-7).

Every file carries the project, scan number, revision and generation date. CSV cells that
a spreadsheet would treat as a formula are prefixed with an apostrophe.
"""

import csv
import io
import json
import re
from collections import Counter, defaultdict
from datetime import UTC, datetime

from app.business.entities import Project, Scan
from app.business.exceptions import BusinessError, ErrorKind
from app.business.rules.catalogue import ANALYSER_NAMES, RULES_BY_ID, SEVERITIES
from app.business.services.findings import findings as finding_service
from app.business.services.findings.findings import architecture_ran
from app.business.transactions import UnitOfWork
from app.persistence.repositories import scans as scans_repo

CONTENTS = ("findings", "quality", "architecture", "summary")
FORMATS = ("csv", "json")


def _meta(project: Project, scan: Scan) -> dict:
    return {
        "project": project.name,
        "scan_number": scan.scan_number,
        "scan_type": scan.scan_type,
        "revision": scan.head_revision,
        "scan_finished_at": scan.finished_at.isoformat() if scan.finished_at else None,
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
    }


def _safe(value: object) -> object:
    if isinstance(value, str) and value[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + value
    return value


def _csv(meta: dict, rows: list[dict], columns: list[str]) -> str:
    buf = io.StringIO()
    meta_cols = ["project", "scan_number", "revision", "generated_at"]
    writer = csv.DictWriter(buf, fieldnames=meta_cols + columns, extrasaction="ignore")
    writer.writeheader()
    for row in rows:
        merged = {**{k: meta[k] for k in meta_cols}, **row}
        writer.writerow({k: _safe(v) for k, v in merged.items()})
    if not rows:  # still record which scan the empty export is for
        writer.writerow({k: _safe(meta[k]) for k in meta_cols})
    return buf.getvalue()


def _finding_rows(items: list[dict]) -> list[dict]:
    return [
        {
            **{k: v for k, v in i.items() if k != "analysers"},
            "analysers": " ".join(i["analysers"]),
        }
        for i in items
    ]


FINDING_COLUMNS = [
    "rule_id",
    "rule_name",
    "category",
    "severity",
    "status",
    "file_path",
    "line_start",
    "line_end",
    "message",
    "analysers",
    "confidence",
    "first_scan_number",
    "fixed_in_scan_number",
    "id",
]


def build(
    uow: UnitOfWork,
    project: Project,
    scan: Scan,
    content: str,
    fmt: str,
    filters: finding_service.Filters,
) -> tuple[str, str, str]:
    """Returns (filename, media type, body)."""
    if content not in CONTENTS or fmt not in FORMATS:
        raise BusinessError(
            ErrorKind.INVALID, "validation_error", "Choose what to export and CSV or JSON."
        )
    runs = scans_repo.runs(uow, scan.id)
    if content == "architecture" and not architecture_ran(runs):
        raise BusinessError(
            ErrorKind.CONFLICT,
            "architecture_not_run",
            "The architecture check did not run in this scan.",
        )
    meta = _meta(project, scan)
    all_rows = finding_service.scan_rows(uow, scan)

    if content == "findings":
        items = finding_service.rows_out(uow, finding_service.apply_filters(all_rows, filters))
        if fmt == "json":
            payload = {**meta, "filters": _filters_out(filters), "findings": items}
        else:
            body = _csv(meta, _finding_rows(items), FINDING_COLUMNS)

    elif content == "quality":
        items = finding_service.rows_out(uow, all_rows)
        by_rule: dict[str, Counter] = defaultdict(Counter)
        by_file: dict[str, Counter] = defaultdict(Counter)
        for i in items:
            by_rule[i["rule_id"]][i["status"]] += 1
            if i["status"] == "OPEN":
                by_file[i["file_path"]][i["severity"]] += 1
        rules = [
            {
                "rule_id": rid,
                "rule_name": RULES_BY_ID[rid].name if rid in RULES_BY_ID else rid,
                "category": RULES_BY_ID[rid].category if rid in RULES_BY_ID else "",
                "analyser": RULES_BY_ID[rid].analyser if rid in RULES_BY_ID else "",
                "open": c["OPEN"],
                "ignored": c["IGNORED"],
                "fixed": c["FIXED"],
            }
            for rid, c in sorted(by_rule.items())
        ]
        if fmt == "json":
            payload = {
                **meta,
                "summary": scan.summary,
                "rules": rules,
                "files": [
                    {"file_path": p, **{s: c[s] for s in SEVERITIES}, "open": sum(c.values())}
                    for p, c in sorted(by_file.items(), key=lambda kv: -sum(kv[1].values()))
                ],
            }
        else:
            body = _csv(
                meta,
                rules,
                ["rule_id", "rule_name", "category", "analyser", "open", "ignored", "fixed"],
            )

    elif content == "architecture":
        arch_rows = [r for r in all_rows if r.finding.rule_id.startswith("CA-ARCH-")]
        items = finding_service.rows_out(uow, arch_rows)
        for item, row in zip(items, arch_rows, strict=True):
            ev = row.evidence or {}
            item["from_layer"] = ev.get("from_layer")
            item["to_layer"] = ev.get("to_layer")
            item["imported_module"] = ev.get("imported_module")
            item["cycle"] = " → ".join(ev.get("cycle") or ev.get("layers") or [])
        architecture = scan.config_snapshot.get("architecture", {})
        if fmt == "json":
            payload = {
                **meta,
                "layers": architecture.get("layers", []),
                "allowed_dependencies": architecture.get("allowed", []),
                "violations": items,
                "counts": dict(Counter(i["rule_id"] for i in items if i["status"] == "OPEN")),
            }
        else:
            body = _csv(
                meta,
                _finding_rows(items),
                [
                    "rule_id",
                    "rule_name",
                    "severity",
                    "status",
                    "file_path",
                    "line_start",
                    "from_layer",
                    "to_layer",
                    "imported_module",
                    "cycle",
                    "message",
                ],
            )

    else:  # summary
        summary = scan.summary or {}
        data = {
            **meta,
            "status": scan.status,
            "analysers": [
                {
                    "analyser": r.analyser,
                    "name": ANALYSER_NAMES.get(r.analyser, r.analyser),
                    "status": r.status,
                    "duration_ms": r.duration_ms,
                }
                for r in runs
            ],
            "open_by_severity": summary.get("by_severity", {}),
            "open_by_analyser": summary.get("by_analyser", {}),
            "new": summary.get("new", 0),
            "fixed": summary.get("fixed", 0),
            "reopened": summary.get("reopened", 0),
            "parsed_files": summary.get("parsed_files"),
            "unparsable_files": summary.get("unparsable_files"),
            "warnings": [w.get("message") for w in scan.warnings],
        }
        if fmt == "json":
            payload = data
        else:
            flat = [
                ("status", scan.status),
                *((f"open_{s.lower()}", data["open_by_severity"].get(s, 0)) for s in SEVERITIES),
                *((f"open_{a.lower()}", n) for a, n in data["open_by_analyser"].items()),
                ("new", data["new"]),
                ("fixed", data["fixed"]),
                ("reopened", data["reopened"]),
                ("parsed_files", data["parsed_files"]),
                ("unparsable_files", data["unparsable_files"]),
                *((f"analyser_{r['analyser'].lower()}", r["status"]) for r in data["analysers"]),
                *(("warning", w) for w in data["warnings"]),
            ]
            body = _csv(meta, [{"metric": k, "value": v} for k, v in flat], ["metric", "value"])

    slug = re.sub(r"[^A-Za-z0-9._-]+", "-", project.name).strip("-") or "project"
    filename = f"codeaudit-{slug}-scan{scan.scan_number}-{content}.{fmt}"
    if fmt == "json":
        return filename, "application/json", json.dumps(payload, indent=2, default=str)
    return filename, "text/csv; charset=utf-8", body


def _filters_out(f: finding_service.Filters) -> dict:
    return {
        "severity": f.severity,
        "category": f.category,
        "file": f.file,
        "analyser": f.analyser,
        "status": f.status,
    }
