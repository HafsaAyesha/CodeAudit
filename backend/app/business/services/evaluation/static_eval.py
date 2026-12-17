"""Module 8 accuracy evaluation (BO-3) and performance benchmark (PER-5), run offline.

Accuracy. Each labelled case is one file with the set of rules it must trigger (empty for a
clean look-alike). A file can hold several defects, so it is scored separately for every
rule: for rule R it is a positive when R is in its labels, and a negative otherwise. Per rule:

    TP  labelled R, reported R        FN  labelled R, not reported R
    FP  not labelled R, reported R    TN  not labelled R, not reported R

recall = TP / (TP + FN) and false-positive rate = FP / (FP + TN). Negatives for a rule are
every other file in the split; "look-alike" negatives are only the clean files written to
resemble that rule, which is the harder and smaller test, so both rates are reported.
The overall figures sum the per-rule counts (micro average) and the per-rule table is kept,
so a weak rule is not hidden behind a good total.

Nothing here touches the API or the database. The run records the Python, analyser and tool
versions, the rule configuration and a hash of the dataset, so a result can be reproduced.
"""

import hashlib
import json
import platform
import time
from collections import defaultdict
from pathlib import Path

from app.business.rules.catalogue import DEFAULT_THRESHOLDS, RULES
from app.business.services.analysis.aggregator import normalise
from app.business.services.analysis.analysers.static import StaticAnalyser
from app.business.services.analysis.base import AnalysisContext
from app.business.services.analysis.index import build_index
from app.business.services.analysis.redaction import mask_strings, redact
from app.core.config import get_settings
from app.persistence.filesystem import datasets
from app.persistence.filesystem import workspace as fs
from app.persistence.static_tools import runner
from app.persistence.static_tools.runner import tool_versions

TOOLS = ("bandit", "detect-secrets", "pylint", "mypy")
STATIC_RULES = [r.id for r in RULES if r.analyser == "STATIC"]


def versions(cases: dict) -> dict:
    tools = tool_versions(TOOLS)
    return {
        "python": platform.python_version(),
        "analyser": f"STATIC {StaticAnalyser.version}",
        "tools": tools,
        "rule_settings": "defaults (every STATIC rule enabled, default severities)",
        "rules": {r.id: r.severity for r in RULES if r.analyser == "STATIC"},
        "thresholds": dict(DEFAULT_THRESHOLDS),
        "dataset_sha256": dataset_hash(cases),
    }


def memory_limit_mb() -> int | None:
    """The worker's memory limit in MB (None if unlimited), recorded by the PER-5 run."""
    return runner.memory_limit_mb()


def load_json(path: str | Path) -> dict:
    return datasets.read_json(path)


def load_cases(path: str | Path) -> dict:
    return datasets.read_json(path)["cases"]


def save_result(path: str | Path, result: dict) -> None:
    datasets.write_json(path, result)


def _materialise(root: Path, cases: dict) -> list[str]:
    for rel, case in cases.items():
        path = root / rel
        fs.write_text(path, case["code"])
    return sorted(cases)


def _rate(num: int, den: int) -> float | None:
    return round(num / den, 4) if den else None


def lookalike_rules(rel: str, case: dict) -> set[str]:
    """The rules a clean case was written to resemble. A case names them in "lookalike_for";
    older splits mark them by file name instead ("sec001_good_*.py" resembles CA-SEC-001)."""
    if case["expect"]:
        return set()
    if "lookalike_for" in case:
        return set(case["lookalike_for"])
    name = Path(rel).name
    return {r for r in STATIC_RULES if name.startswith(_prefix(r) + "_good")}


def _prefix(rule: str) -> str:
    return rule.lower().replace("ca-", "").replace("-", "")  # CA-SEC-001 -> sec001


def evaluate(cases: dict) -> dict:
    """Run STATIC on every case of one split and score it per rule and overall.

    A case may name, in "out_of_scope", rules for which it is a positive that falls under a
    documented, owner-accepted limit (CA-BUG-004, CA-BUG-008). Such a positive always counts
    in the overall figures; it is only left out of the separate in-scope recall."""
    with fs.temporary_directory("codeaudit-static-eval-") as root:
        files = _materialise(root, cases)
        index = build_index(root, files)
        ctx = AnalysisContext(
            root=root,
            index=index,
            target_files=tuple(f for f in files if f in index.by_path),
            rule_settings={},
            thresholds=dict(DEFAULT_THRESHOLDS),
            architecture={},
        )
        started = time.monotonic()
        result = StaticAnalyser().run(ctx)
        seconds = time.monotonic() - started
    reported: dict[str, set[str]] = defaultdict(set)
    for f in result.findings:
        reported[f.file_path].add(f.rule_id)

    per_rule: dict[str, dict] = {}
    errors: list[dict] = []
    for rule in STATIC_RULES:
        c = {"tp": 0, "fn": 0, "fp": 0, "tn": 0, "lookalike_fp": 0, "lookalike_n": 0}
        c.update({"in_scope_tp": 0, "in_scope_fn": 0, "out_of_scope_positives": []})
        for rel, case in cases.items():
            expected = rule in case["expect"]
            got = rule in reported.get(rel, set())
            if expected:
                c["tp" if got else "fn"] += 1
                limit = case.get("out_of_scope", {}).get(rule)
                if limit:
                    c["out_of_scope_positives"].append({"file": rel, "limit": limit, "found": got})
                else:
                    c["in_scope_tp" if got else "in_scope_fn"] += 1
            else:
                c["fp" if got else "tn"] += 1
                if rule in lookalike_rules(rel, case):
                    c["lookalike_n"] += 1
                    c["lookalike_fp"] += got
            if expected != got:
                errors.append({"rule": rule, "file": rel, "kind": "FN" if expected else "FP"})
        c["positives"] = c["tp"] + c["fn"]
        c["negatives"] = c["fp"] + c["tn"]
        c["recall"] = _rate(c["tp"], c["positives"])
        c["fp_rate"] = _rate(c["fp"], c["negatives"])
        c["lookalike_fp_rate"] = _rate(c["lookalike_fp"], c["lookalike_n"])
        c["in_scope_recall"] = _rate(c["in_scope_tp"], c["in_scope_tp"] + c["in_scope_fn"])
        per_rule[rule] = c

    keys = ("tp", "fn", "fp", "tn", "lookalike_fp", "lookalike_n", "in_scope_tp", "in_scope_fn")
    total = {k: sum(c[k] for c in per_rule.values()) for k in keys}
    overall = {
        **total,
        "positives": total["tp"] + total["fn"],
        "negatives": total["fp"] + total["tn"],
        "recall": _rate(total["tp"], total["tp"] + total["fn"]),
        "fp_rate": _rate(total["fp"], total["fp"] + total["tn"]),
        "lookalike_fp_rate": _rate(total["lookalike_fp"], total["lookalike_n"]),
        "in_scope_recall": _rate(total["in_scope_tp"], total["in_scope_tp"] + total["in_scope_fn"]),
        "clean_files_with_any_finding": sum(
            1 for rel, case in cases.items() if not case["expect"] and reported.get(rel)
        ),
        "clean_files": sum(1 for case in cases.values() if not case["expect"]),
        "defective_files": sum(1 for case in cases.values() if case["expect"]),
    }
    below = [
        r
        for r, c in per_rule.items()
        if (c["recall"] is not None and c["recall"] < RECALL_TARGET)
        or (c["fp_rate"] is not None and c["fp_rate"] > FP_RATE_TARGET)
    ]
    return {
        "files": len(cases),
        "seconds": round(seconds, 2),
        "overall": overall,
        "per_rule": per_rule,
        "rules_below_target": below,
        "errors": sorted(errors, key=lambda e: (e["rule"], e["file"])),
    }


RECALL_TARGET = 0.8  # BO-3: at least 80% recall
FP_RATE_TARGET = 0.1  # BO-3: a false-positive rate of no more than 10%


def _calc(num: int, den: int) -> str:
    return f"{num}/{den} = {num / den:.2%}" if den else f"{num}/0 (no cases)"


def bo3_decision(result: dict) -> dict:
    """Compare a result with BO-3. "Met" needs the overall recall and false-positive rate on
    target and no rule below target; a weak rule is never averaged away. Every shortfall is
    listed with its counts and calculation."""
    o = result["overall"]
    failures = []
    if o["recall"] is None or o["recall"] < RECALL_TARGET:
        failures.append(
            {"scope": "overall", "metric": "recall", "calculation": _calc(o["tp"], o["positives"])}
        )
    if o["fp_rate"] is None or o["fp_rate"] > FP_RATE_TARGET:
        failures.append(
            {"scope": "overall", "metric": "fp_rate", "calculation": _calc(o["fp"], o["negatives"])}
        )
    for rule, c in result["per_rule"].items():
        if c["recall"] is not None and c["recall"] < RECALL_TARGET:
            failures.append(
                {"scope": rule, "metric": "recall", "calculation": _calc(c["tp"], c["positives"])}
            )
        if c["fp_rate"] is not None and c["fp_rate"] > FP_RATE_TARGET:
            failures.append(
                {"scope": rule, "metric": "fp_rate", "calculation": _calc(c["fp"], c["negatives"])}
            )
    lookalike_above = {
        rule: _calc(c["lookalike_fp"], c["lookalike_n"])
        for rule, c in result["per_rule"].items()
        if c["lookalike_fp_rate"] is not None and c["lookalike_fp_rate"] > FP_RATE_TARGET
    }
    return {
        "targets": {"recall_at_least": RECALL_TARGET, "fp_rate_at_most": FP_RATE_TARGET},
        "overall_recall": _calc(o["tp"], o["positives"]),
        "overall_fp_rate": _calc(o["fp"], o["negatives"]),
        "overall_in_scope_recall": _calc(o["in_scope_tp"], o["in_scope_tp"] + o["in_scope_fn"]),
        "failures": failures,
        "lookalike_fp_rate_above_target": lookalike_above,
        "status": "Met" if not failures else "Not Met",
    }


def apply_label_corrections(result: dict, corrections: list[dict]) -> dict:
    """The metrics of a recorded result after correcting labels found wrong later, computed
    from the recorded findings without running STATIC again. Each correction names a file,
    and the rules added to or removed from its labels. A rule added turns a recorded FP into
    a TP (or a TN into an FN); a rule removed turns a TP into an FP (or an FN into a TN).
    The recorded result is not changed; the corrected one says which corrections it applies."""
    import copy

    out = copy.deepcopy(result)
    errors = {(e["rule"], e["file"]): e["kind"] for e in out["errors"]}
    for fix in corrections:
        for rule in fix.get("add", []):
            c = out["per_rule"][rule]
            kind = errors.pop((rule, fix["file"]), None)
            if kind == "FP":
                c["fp"] -= 1
                c["tp"] += 1
                c["in_scope_tp"] += 1
            else:  # recorded as a TN: not reported, so now a missed positive
                c["tn"] -= 1
                c["fn"] += 1
                c["in_scope_fn"] += 1
                errors[(rule, fix["file"])] = "FN"
        for rule in fix.get("remove", []):
            c = out["per_rule"][rule]
            kind = errors.pop((rule, fix["file"]), None)
            if kind == "FN":
                c["fn"] -= 1
                c["in_scope_fn"] -= 1
                c["tn"] += 1
            else:
                c["tp"] -= 1
                c["in_scope_tp"] -= 1
                c["fp"] += 1
                errors[(rule, fix["file"])] = "FP"
    for c in out["per_rule"].values():
        c["positives"] = c["tp"] + c["fn"]
        c["negatives"] = c["fp"] + c["tn"]
        c["recall"] = _rate(c["tp"], c["positives"])
        c["fp_rate"] = _rate(c["fp"], c["negatives"])
        c["in_scope_recall"] = _rate(c["in_scope_tp"], c["in_scope_tp"] + c["in_scope_fn"])
    o = out["overall"]
    for k in ("tp", "fn", "fp", "tn", "in_scope_tp", "in_scope_fn"):
        o[k] = sum(c[k] for c in out["per_rule"].values())
    o["positives"], o["negatives"] = o["tp"] + o["fn"], o["fp"] + o["tn"]
    o["recall"] = _rate(o["tp"], o["positives"])
    o["fp_rate"] = _rate(o["fp"], o["negatives"])
    o["in_scope_recall"] = _rate(o["in_scope_tp"], o["in_scope_tp"] + o["in_scope_fn"])
    out["errors"] = [{"rule": r, "file": f, "kind": k} for (r, f), k in sorted(errors.items())]
    out["rules_below_target"] = [
        r
        for r, c in out["per_rule"].items()
        if (c["recall"] is not None and c["recall"] < RECALL_TARGET)
        or (c["fp_rate"] is not None and c["fp_rate"] > FP_RATE_TARGET)
    ]
    out["bo3"] = bo3_decision(out)
    out["label_corrections"] = corrections
    out["derived_from"] = "the recorded result with label corrections applied; STATIC not re-run"
    return out


def dataset_check(cases: dict, others: dict[str, dict], minimum: int = 10) -> list[str]:
    """Problems that make a split unfit for the final BO-3 run, found without running STATIC:
    fewer than ``minimum`` positives or look-alike negatives for a rule, a case without
    provenance, a label that is not a STATIC rule, code that does not parse, or a case whose
    code also appears in another split."""
    import ast

    problems = []
    positives: dict[str, int] = defaultdict(int)
    lookalikes: dict[str, int] = defaultdict(int)
    seen = {
        _normal(case["code"]): name
        for name, split in others.items()
        for case in split.values()
        if case["code"].strip()
    }
    for rel, case in cases.items():
        for rule in case["expect"]:
            positives[rule] += 1
        for rule in lookalike_rules(rel, case):
            lookalikes[rule] += 1
        unknown = set(case["expect"]) - set(STATIC_RULES)
        if unknown:
            problems.append(f"{rel}: unknown rules {sorted(unknown)}")
        if not case.get("provenance"):
            problems.append(f"{rel}: no provenance")
        try:
            ast.parse(case["code"])
        except SyntaxError:
            problems.append(f"{rel}: does not parse")
        if case["code"].strip() and _normal(case["code"]) in seen:
            problems.append(f"{rel}: same code as a case in {seen[_normal(case['code'])]}")
    for rule in STATIC_RULES:
        if positives[rule] < minimum:
            problems.append(f"{rule}: {positives[rule]} positives, fewer than {minimum}")
        if lookalikes[rule] < minimum:
            problems.append(
                f"{rule}: {lookalikes[rule]} look-alike negatives, fewer than {minimum}"
            )
    return problems


def _normal(code: str) -> str:
    return "\n".join(line.rstrip() for line in code.strip().splitlines())


def dataset_counts(cases: dict) -> dict:
    """Positives and look-alike negatives per rule, and the totals."""
    per_rule = {
        rule: {
            "positives": sum(rule in c["expect"] for c in cases.values()),
            "lookalike_negatives": sum(rule in lookalike_rules(r, c) for r, c in cases.items()),
        }
        for rule in STATIC_RULES
    }
    return {
        "files": len(cases),
        "defective_files": sum(1 for c in cases.values() if c["expect"]),
        "clean_files": sum(1 for c in cases.values() if not c["expect"]),
        "per_rule": per_rule,
    }


def dataset_hash(cases: dict) -> str:
    return hashlib.sha256(json.dumps(cases, sort_keys=True).encode()).hexdigest()


def file_exists(path: str | Path) -> bool:
    return datasets.exists(path)


def now_utc() -> str:
    from datetime import UTC, datetime

    return datetime.now(UTC).isoformat(timespec="seconds")


def environment() -> dict:
    """The machine a PER-5 run is on, as the run sees it. Recorded with every result."""
    cgroup = runner.memory_limit_mb()
    available, total = runner.cpu_counts()
    physical = runner.physical_memory_mb()
    return {
        "python": platform.python_version(),
        "python_implementation": platform.python_implementation(),
        "platform": platform.platform(),
        "hostname": platform.node(),
        "cpus_available": available,  # CPUs this process may run on
        "cpus_total": total,
        "cpu_quota": runner.cpu_quota(),  # cgroup CPU limit in CPUs, None when there is none
        "memory_limit_mb": cgroup,  # cgroup limit, None when there is none
        "physical_memory_mb": physical,
        # The memory the scan can use: the cgroup limit when one is set, otherwise the RAM.
        "effective_memory_mb": cgroup if cgroup is not None else physical,
        "workspace_free_mb": fs.workspace_free_mb(),
        "tools": tool_versions(TOOLS),
    }


def peak_memory_mb() -> dict:
    """Peak resident memory of this process and of its largest finished child (a tool), in MB.
    Linux reports ru_maxrss in KB; where the resource module is missing it is not supported."""
    try:
        import resource
    except ImportError:  # not available on this platform
        return {"supported": False}
    return {
        "supported": True,
        "benchmark_process": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024,
        "largest_tool_process": resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss // 1024,
    }


def benchmark(files: dict[str, str], analysers: list, architecture: dict | None = None) -> dict:
    """PER-5: index a generated repository, run the analysers on every file as a full scan
    does, normalise the findings as Module 13 does, and time each step. A failing analyser is
    recorded and the others still run; nothing is retried or left out.

    The analysers get the same deadline a scan worker gives them: Module 7's scan time limit
    (SCAN_TIME_LIMIT_SECONDS), counted from the start. The benchmark sets no deadline of its
    own; PER-5's 10 minutes is checked on the result."""
    wall = time.monotonic()
    deadline = wall + get_settings().scan_time_limit_seconds
    with fs.temporary_directory("codeaudit-per5-", in_workspace=True) as root:
        paths = _materialise(root, {rel: {"code": code} for rel, code in files.items()})
        started = time.monotonic()
        index = build_index(root, paths)
        timings = {"index": round(time.monotonic() - started, 2)}
        ctx = AnalysisContext(
            root=root,
            index=index,
            target_files=tuple(paths),
            rule_settings={},
            thresholds=dict(DEFAULT_THRESHOLDS),
            architecture=architecture or {},
            deadline=deadline,
        )
        counts: dict = {}
        covered: dict[str, int] = {}
        failures: dict[str, str] = {}
        results: dict = {}
        for analyser in analysers:
            started = time.monotonic()
            try:
                result = analyser.run(ctx)
            except Exception as exc:  # recorded as evidence; PER-5 is then not met
                timings[analyser.id] = round(time.monotonic() - started, 2)
                failures[analyser.id] = f"{type(exc).__name__}: {mask_strings(str(exc))}"
                continue
            timings[analyser.id] = round(time.monotonic() - started, 2)
            results[analyser.id] = result.findings
            counts[analyser.id] = len(result.findings)
            covered[analyser.id] = len(result.covered_files)
            if analyser.id == "STATIC":
                by_rule: dict[str, int] = defaultdict(int)
                for f in result.findings:
                    by_rule[f.rule_id] += 1
                counts["STATIC_by_rule"] = dict(sorted(by_rule.items()))
        started = time.monotonic()
        redact(index, results)
        normalised = normalise(results, {})
        timings["aggregation"] = round(time.monotonic() - started, 2)
        parse_failures = len(index.parse_failures)
    return {
        "files": len(files),
        "parsed_files": len(paths) - parse_failures,
        "lines": sum(code.count("\n") for code in files.values()),
        "configuration": {
            "analysers": [a.id for a in analysers],
            "rule_settings": "defaults (every rule enabled, default severities)",
            "thresholds": dict(DEFAULT_THRESHOLDS),
            "architecture": architecture or {},
            "target_files": "every file (full scan)",
            "scan_time_limit_seconds": get_settings().scan_time_limit_seconds,
        },
        "seconds": timings,
        "total_seconds": round(sum(timings.values()), 2),
        "elapsed_seconds": round(time.monotonic() - wall, 2),
        "covered_files": covered,
        "findings": {**counts, "after_aggregation": len(normalised)},
        "failures": failures,
    }
