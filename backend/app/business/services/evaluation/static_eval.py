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
        "dataset_sha256": hashlib.sha256(json.dumps(cases, sort_keys=True).encode()).hexdigest(),
    }


def memory_limit_mb() -> int | None:
    """The worker's memory limit in MB (None if unlimited), recorded by the PER-5 run."""
    return runner.memory_limit_mb()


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


def evaluate(cases: dict) -> dict:
    """Run STATIC on every case of one split and score it per rule and overall."""
    with fs.temporary_directory("codeaudit-static-eval-") as root:
        files = _materialise(root, cases)
        index = build_index(root, files)
        ctx = AnalysisContext(
            root=root,
            index=index,
            target_files=[f for f in files if f in index.by_path],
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
        prefix = rule.lower().replace("ca-", "").replace("-", "")  # sec001
        c = {"tp": 0, "fn": 0, "fp": 0, "tn": 0, "lookalike_fp": 0, "lookalike_n": 0}
        for rel, case in cases.items():
            expected = rule in case["expect"]
            got = rule in reported.get(rel, set())
            lookalike = not case["expect"] and Path(rel).name.startswith(f"{prefix}_good")
            if expected:
                c["tp" if got else "fn"] += 1
            else:
                c["fp" if got else "tn"] += 1
                if lookalike:
                    c["lookalike_n"] += 1
                    c["lookalike_fp"] += got
            if expected != got:
                errors.append({"rule": rule, "file": rel, "kind": "FN" if expected else "FP"})
        c["recall"] = _rate(c["tp"], c["tp"] + c["fn"])
        c["fp_rate"] = _rate(c["fp"], c["fp"] + c["tn"])
        c["lookalike_fp_rate"] = _rate(c["lookalike_fp"], c["lookalike_n"])
        per_rule[rule] = c

    total = {k: sum(c[k] for c in per_rule.values()) for k in ("tp", "fn", "fp", "tn")}
    look_fp = sum(c["lookalike_fp"] for c in per_rule.values())
    look_n = sum(c["lookalike_n"] for c in per_rule.values())
    overall = {
        **total,
        "recall": _rate(total["tp"], total["tp"] + total["fn"]),
        "fp_rate": _rate(total["fp"], total["fp"] + total["tn"]),
        "lookalike_fp_rate": _rate(look_fp, look_n),
        "clean_files_with_any_finding": sum(
            1 for rel, case in cases.items() if not case["expect"] and reported.get(rel)
        ),
        "clean_files": sum(1 for case in cases.values() if not case["expect"]),
    }
    below = [
        r
        for r, c in per_rule.items()
        if (c["recall"] is not None and c["recall"] < 0.8)
        or (c["fp_rate"] is not None and c["fp_rate"] > 0.1)
    ]
    return {
        "files": len(cases),
        "seconds": round(seconds, 2),
        "overall": overall,
        "per_rule": per_rule,
        "rules_below_target": below,
        "errors": sorted(errors, key=lambda e: (e["rule"], e["file"])),
    }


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
            target_files=paths,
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
