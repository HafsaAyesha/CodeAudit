"""Held-out evaluation and baseline comparison (FR19.7, BO-1).

Scores an export on test.jsonl with the runtime predictor and its calibrated threshold, so
the numbers describe what users will see. Baselines (a rule-based tool, a general-purpose
LLM) are compared from their own prediction files: JSONL lines of
``{"id": ..., "label": ..., "seconds": ..., "cost_usd": ...}``.
"""

import argparse
import json

from app.business.services.evaluation.evaluation import evaluate_model


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--model", required=True, help="export directory")
    p.add_argument("--test", required=True, help="held-out test.jsonl")
    p.add_argument("--baseline", action="append", default=[], metavar="NAME=PATH")
    p.add_argument("--out", help="write the report here as JSON")
    args = p.parse_args(argv)
    baselines = dict(item.partition("=")[::2] for item in args.baseline)
    result = evaluate_model(args.model, args.test, baselines, args.out)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
