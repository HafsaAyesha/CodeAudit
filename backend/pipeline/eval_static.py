"""Static Analysis Engine accuracy evaluation (BO-3, Module 8, run as part of Module 10).

    uv run python -m pipeline.eval_static --split development

The labelled cases are in pipeline/data/static_eval/:

* ``development.json``: written from the specification's examples while the rules were built.
* ``heldout.json``: the first held-out split (9 December 2026). Its examples and labels have
  since been inspected, so it is retired: development evidence only, never a blind test.
* ``heldout_v2.json``: the fresh held-out split for the final BO-3 run, with at least 10
  positives and 10 look-alike negatives per rule. It is frozen: ``heldout_v2.lock.json``
  holds its SHA-256, recorded before the first evaluation.

The final run is made once, on Python 3.12, and refuses to overwrite an earlier result:

    uv run python -m pipeline.eval_static --split heldout_v2 --final \\
        --out results/static_heldout_v2.json

``--apply-corrections results/static_heldout_v2.json`` recomputes the recorded result with
the label corrections in ``heldout_v2.corrections.json``, without running STATIC; the
recorded result itself is never changed.

``--check`` validates a split without running STATIC (counts per rule, provenance, parsing,
no code shared with another split) and prints only the problems, never the cases.

Every result records the Python and tool versions, the rule configuration, the dataset hash,
the time, the positive and negative counts, every false positive and false negative, the
per-rule and overall metrics and the BO-3 decision. A rule below target is listed, never
averaged away.
"""

import argparse
import json
import platform
from pathlib import Path

from app.business.services.evaluation.static_eval import (
    apply_label_corrections,
    bo3_decision,
    dataset_check,
    dataset_counts,
    dataset_hash,
    evaluate,
    file_exists,
    load_cases,
    load_json,
    now_utc,
    save_result,
    versions,
)

DATA = Path(__file__).parent / "data" / "static_eval"
SPLITS = {
    "development": "development.json",
    "heldout": "heldout.json",  # retired: inspected after its first run
    "heldout_v2": "heldout_v2.json",
}
RETIRED = {"heldout": "inspected after its 9 December 2026 run; development evidence only"}
FINAL_SPLIT = "heldout_v2"
FINAL_PYTHON = "3.12"
LOCK = DATA / "heldout_v2.lock.json"
CORRECTIONS = DATA / "heldout_v2.corrections.json"


def final_problems(cases: dict, out: str | None) -> list[str]:
    """Reasons the final BO-3 run may not go ahead."""
    problems = []
    if not platform.python_version().startswith(FINAL_PYTHON + "."):
        problems.append(f"Python {platform.python_version()}, the final run needs {FINAL_PYTHON}")
    if not file_exists(LOCK):
        problems.append(f"{LOCK.name} is missing: freeze the split before the final run")
    elif load_json(LOCK)["sha256"] != dataset_hash(cases):
        problems.append("the split's SHA-256 differs from the frozen hash")
    if not out:
        problems.append("--out is required")
    elif file_exists(out):
        problems.append(f"{out} exists: the final run is made once and never overwritten")
    return problems


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--split", choices=sorted(SPLITS), default="development")
    p.add_argument("--out", help="write the full result as JSON here")
    p.add_argument("--check", action="store_true", help="validate the split; do not run STATIC")
    p.add_argument("--final", action="store_true", help="the one final BO-3 run on heldout_v2")
    p.add_argument(
        "--apply-corrections",
        metavar="RESULT",
        help="recompute a recorded heldout_v2 result with the label corrections; STATIC is "
        "not run and the recorded result is not changed",
    )
    args = p.parse_args(argv)
    if args.apply_corrections:
        fixes = load_json(CORRECTIONS)
        recorded = load_json(args.apply_corrections)
        if recorded["versions"]["dataset_sha256"] != fixes["dataset_sha256"]:
            p.error("the corrections are for another dataset")
        corrected = apply_label_corrections(recorded, fixes["corrections"])
        if args.out:
            save_result(args.out, corrected)
        print(json.dumps({"overall": corrected["overall"], "bo3": corrected["bo3"]}, indent=2))
        return 0

    cases = load_cases(DATA / SPLITS[args.split])

    if args.check:
        others = {
            name: load_cases(DATA / file)
            for name, file in SPLITS.items()
            if name != args.split and file_exists(DATA / file)
        }
        problems = dataset_check(cases, others)
        counts = dataset_counts(cases)
        print(json.dumps({k: counts[k] for k in ("files", "defective_files", "clean_files")}))
        print(f"sha256 {dataset_hash(cases)}")
        print("\n".join(problems) or "no problems")
        return 1 if problems else 0

    if args.final:
        if args.split != FINAL_SPLIT:
            p.error(f"--final is only for {FINAL_SPLIT}")
        problems = final_problems(cases, args.out)
        if problems:
            print("final run refused:\n" + "\n".join(problems))
            return 2

    started = now_utc()
    result = {
        "split": args.split,
        "final": args.final,
        "retired": RETIRED.get(args.split),
        "evaluated_at": started,
        "versions": versions(cases),
        "counts": dataset_counts(cases),
        **evaluate(cases),
    }
    result["bo3"] = bo3_decision(result)
    if args.out:
        save_result(args.out, result)
    print(f"{args.split}: {result['files']} files, {result['seconds']} s, at {started}")
    header = ("rule", "pos", "neg", "look", "TP", "FN", "FP", "TN", "recall", "FPR", "look FPR")
    print("{:<12}{:>5}{:>5}{:>5}{:>4}{:>4}{:>4}{:>5}{:>8}{:>7}{:>9}".format(*header))
    for rule, c in result["per_rule"].items():
        look = "" if c["lookalike_fp_rate"] is None else f"{c['lookalike_fp_rate']:.2f}"
        print(
            f"{rule:<12}{c['positives']:>5}{c['negatives']:>5}{c['lookalike_n']:>5}"
            f"{c['tp']:>4}{c['fn']:>4}{c['fp']:>4}{c['tn']:>5}"
            f"{c['recall']:>8.2f}{c['fp_rate']:>7.3f}{look:>9}"
        )
    print(json.dumps(result["overall"]))
    print(json.dumps(result["bo3"], indent=2))
    for e in result["errors"]:
        print(f"  {e['kind']} {e['rule']} {e['file']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
