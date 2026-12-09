"""Static Analysis Engine accuracy evaluation (BO-3, Module 8, run as part of Module 10).

    uv run python -m pipeline.eval_static --split heldout --out results/static_heldout.json

The labelled cases are in pipeline/data/static_eval/: ``development.json`` holds the cases
written from the specification's examples while the rules were built; ``heldout.json`` holds
other idioms written after the rule logic was frozen and is never used to tune the rules.
Report the held-out figures. Every rule outside the target (recall below 80% or a
false-positive rate above 10%) is listed for investigation, not averaged away.
"""

import argparse
import json
from pathlib import Path

from app.business.services.evaluation.static_eval import (
    evaluate,
    load_cases,
    save_result,
    versions,
)

DATA = Path(__file__).parent / "data" / "static_eval"


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--split", choices=["development", "heldout"], default="heldout")
    p.add_argument("--out", help="write the full result as JSON here")
    args = p.parse_args(argv)
    cases = load_cases(DATA / f"{args.split}.json")
    result = {"split": args.split, "versions": versions(cases), **evaluate(cases)}
    if args.out:
        save_result(args.out, result)
    print(f"{args.split}: {result['files']} files, {result['seconds']} s")
    header = ("rule", "TP", "FN", "FP", "TN", "recall", "FPR", "look-alike FPR")
    print("{:<12}{:>4}{:>4}{:>4}{:>5}{:>8}{:>7}{:>16}".format(*header))
    for rule, c in result["per_rule"].items():
        look = "" if c["lookalike_fp_rate"] is None else f"{c['lookalike_fp_rate']:.2f}"
        print(
            f"{rule:<12}{c['tp']:>4}{c['fn']:>4}{c['fp']:>4}{c['tn']:>5}"
            f"{c['recall']:>8.2f}{c['fp_rate']:>7.3f}{look:>16}"
        )
    print(json.dumps(result["overall"]))
    print("below target:", result["rules_below_target"] or "none")
    for e in result["errors"]:
        print(f"  {e['kind']} {e['rule']} {e['file']}")


if __name__ == "__main__":
    main()
