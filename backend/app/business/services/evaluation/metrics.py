"""Classifier metrics and threshold calibration (FR19.5, FR19.7, BO-1)."""

from collections.abc import Sequence

from app.business.entities.evaluation import NO_DEFECT

TARGET_MACRO_F1 = 0.60  # BO-1
TARGET_MACRO_FPR = 0.10  # BO-1


def decide(probs: Sequence[float], keys: Sequence[str], threshold: float) -> str:
    """The reported class: the most likely one, or no defect when it is below the threshold
    (the runtime does the same, FR14.5)."""
    best = max(range(len(probs)), key=probs.__getitem__)
    return keys[best] if probs[best] >= threshold else NO_DEFECT


def report(gold: Sequence[str], predicted: Sequence[str], keys: Sequence[str]) -> dict:
    """Per-category precision, recall, F1, false positives and false-positive rate, and their
    macro averages over the defect categories."""
    categories = [k for k in keys if k != NO_DEFECT]
    per: dict[str, dict] = {}
    for c in categories:
        tp = sum(g == c and p == c for g, p in zip(gold, predicted, strict=True))
        fp = sum(g != c and p == c for g, p in zip(gold, predicted, strict=True))
        fn = sum(g == c and p != c for g, p in zip(gold, predicted, strict=True))
        tn = len(gold) - tp - fp - fn
        precision = tp / (tp + fp) if tp + fp else 0.0
        recall = tp / (tp + fn) if tp + fn else 0.0
        f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
        per[c] = {
            "support": tp + fn,
            "precision": round(precision, 4),
            "recall": round(recall, 4),
            "f1": round(f1, 4),
            "false_positives": fp,
            "false_positive_rate": round(fp / (fp + tn), 4) if fp + tn else 0.0,
        }
    n = len(categories) or 1
    macro_f1 = sum(v["f1"] for v in per.values()) / n
    macro_fpr = sum(v["false_positive_rate"] for v in per.values()) / n
    return {
        "samples": len(gold),
        "per_category": per,
        "macro_f1": round(macro_f1, 4),
        "macro_false_positive_rate": round(macro_fpr, 4),
        "meets_bo1": macro_f1 >= TARGET_MACRO_F1 and macro_fpr <= TARGET_MACRO_FPR,
    }


def calibrate_threshold(
    probabilities: Sequence[Sequence[float]],
    gold: Sequence[str],
    keys: Sequence[str],
    max_fpr: float = TARGET_MACRO_FPR,
) -> tuple[float, dict]:
    """Pick the threshold on the validation set (never the test set, FR19.5): the best macro
    F1 among thresholds whose macro false-positive rate is within ``max_fpr``; if none is, the
    threshold with the lowest false-positive rate."""
    best: tuple[tuple, float, dict] | None = None
    for step in range(5, 100):
        t = step / 100
        r = report(gold, [decide(p, keys, t) for p in probabilities], keys)
        within = r["macro_false_positive_rate"] <= max_fpr
        score = (within, r["macro_f1"] if within else -r["macro_false_positive_rate"], -t)
        if best is None or score > best[0]:
            best = (score, t, r)
    assert best is not None
    return best[1], best[2]
