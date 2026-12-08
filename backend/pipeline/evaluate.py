"""Held-out evaluation and baseline comparison (FR19.7, BO-1).

Scores an export on test.jsonl with the runtime predictor and its calibrated threshold, so
the numbers describe what users will see. Baselines (a rule-based tool, a general-purpose
LLM) are compared from their own prediction files: JSONL lines of
``{"id": ..., "label": ..., "seconds": ..., "cost_usd": ...}``.
"""

import argparse
import json
import time
from pathlib import Path

from pipeline.common import NO_DEFECT, label_names, read_samples
from pipeline.metrics import decide, report


def baseline_report(path: str, test, keys) -> dict:
    preds = {}
    seconds = cost = 0.0
    for line in Path(path).read_text().splitlines():
        if line.strip():
            d = json.loads(line)
            preds[str(d["id"])] = d.get("label") or NO_DEFECT
            seconds += float(d.get("seconds", 0))
            cost += float(d.get("cost_usd", 0))
    r = report([s.label for s in test], [preds.get(s.id, NO_DEFECT) for s in test], keys)
    r["seconds_per_sample"] = round(seconds / max(1, len(test)), 4)
    r["cost_usd"] = round(cost, 4)
    r["missing_predictions"] = sum(s.id not in preds for s in test)
    return r


def main(argv: list[str] | None = None) -> None:
    from app.persistence.ml.model import GraphCodeBERTPredictor
    from pipeline.train import to_prepared

    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--model", required=True, help="export directory")
    p.add_argument("--test", required=True, help="held-out test.jsonl")
    p.add_argument("--baseline", action="append", default=[], metavar="NAME=PATH")
    p.add_argument("--out", help="write the report here as JSON")
    args = p.parse_args(argv)

    predictor = GraphCodeBERTPredictor(args.model)
    manifest = predictor.manifest
    keys = label_names([{"rule_id": lab.rule_id} for lab in manifest.labels])
    test = read_samples(args.test)
    start = time.perf_counter()
    probs = predictor.predict([to_prepared(s) for s in test])
    elapsed = time.perf_counter() - start

    result = {
        "model_version": manifest.model_version,
        "threshold": manifest.threshold,
        "classifier": report(
            [s.label for s in test], [decide(p, keys, manifest.threshold) for p in probs], keys
        ),
        "baselines": {},
    }
    result["classifier"]["seconds_per_sample"] = round(elapsed / max(1, len(test)), 4)
    result["classifier"]["cost_usd"] = 0.0  # runs on CodeAudit's own CPU
    for item in args.baseline:
        name, _, path = item.partition("=")
        result["baselines"][name] = baseline_report(path, test, keys)
    text = json.dumps(result, indent=2)
    if args.out:
        Path(args.out).write_text(text)
    print(text)


if __name__ == "__main__":
    main()
