"""Evaluating the exported classifier on the held-out test set against baselines
(Module 10, FR19.7, BO-1, BO-2)."""

import time

from app.business.entities.evaluation import NO_DEFECT, Sample
from app.business.services.analysis.ml_model import open_predictor
from app.business.services.evaluation.metrics import decide, report
from app.business.services.evaluation.samples import label_names, to_prepared
from app.persistence.filesystem import datasets


def baseline_report(path: str, test: list[Sample], keys: list[str]) -> dict:
    preds = {}
    seconds = cost = 0.0
    for d in datasets.read_jsonl(path):
        preds[str(d["id"])] = d.get("label") or NO_DEFECT
        seconds += float(d.get("seconds", 0))
        cost += float(d.get("cost_usd", 0))
    r = report([s.label for s in test], [preds.get(s.id, NO_DEFECT) for s in test], keys)
    r["seconds_per_sample"] = round(seconds / max(1, len(test)), 4)
    r["cost_usd"] = round(cost, 4)
    r["missing_predictions"] = sum(s.id not in preds for s in test)
    return r


def evaluate_model(
    model_dir: str, test_path: str, baselines: dict[str, str], out: str | None = None
) -> dict:
    """Classifier metrics on the test set, plus each baseline's predictions file."""
    predictor = open_predictor(model_dir)
    manifest = predictor.manifest
    keys = label_names([{"rule_id": lab.rule_id} for lab in manifest.labels])
    test = datasets.read_samples(test_path)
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
    for name, path in baselines.items():
        result["baselines"][name] = baseline_report(path, test, keys)
    if out:
        datasets.write_json(out, result)
    return result
