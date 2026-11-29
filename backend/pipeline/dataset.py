"""Dataset preparation (FR19.1, FR19.3, FR19.4).

Input is a JSONL file of candidate samples, one function each, already generated or collected
from benchmark tasks, LLM solutions and controlled mutation, with candidate labels assigned
from provenance (FR19.1, FR19.2). Running benchmark tests to confirm labels happens before
this step, in an isolated environment with no network (see docs/ml-classifier.md); this module
never runs sample code.

This step keeps only label-map categories, measures annotator agreement, removes exact and
near duplicates and splits by task so no task is in more than one set.
"""

import argparse
import hashlib
import io
import json
import tokenize
from collections import Counter
from itertools import combinations
from pathlib import Path

from pipeline.common import (
    DEFAULT_LABELS,
    Sample,
    label_names,
    read_labels,
    read_samples,
    write_samples,
)

NEAR_DUPLICATE_JACCARD = 0.9
SPLITS = (("train", 0.70), ("validation", 0.15), ("test", 0.15))


def code_tokens(code: str) -> list[str]:
    """Tokens without comments, whitespace or layout, so formatting changes do not count."""
    skip = {tokenize.COMMENT, tokenize.NL, tokenize.NEWLINE, tokenize.INDENT, tokenize.DEDENT,
            tokenize.ENCODING, tokenize.ENDMARKER}  # fmt: skip
    try:
        return [
            t.string
            for t in tokenize.generate_tokens(io.StringIO(code).readline)
            if t.type not in skip
        ]
    except (tokenize.TokenError, SyntaxError, IndentationError):
        return code.split()


def shingles(tokens: list[str], n: int = 3) -> set[tuple[str, ...]]:
    if len(tokens) < n:
        return {tuple(tokens)}
    return {tuple(tokens[i : i + n]) for i in range(len(tokens) - n + 1)}


def deduplicate(
    samples: list[Sample], threshold: float = NEAR_DUPLICATE_JACCARD
) -> tuple[list[Sample], dict]:
    """Drop exact duplicates (same tokens) and near duplicates (token 3-gram Jaccard at or
    above ``threshold``). The first sample of each group is kept."""
    kept: list[Sample] = []
    kept_shingles: list[set] = []
    seen: set[str] = set()
    exact = near = 0
    for s in samples:
        toks = code_tokens(s.code)
        digest = hashlib.sha256("\x00".join(toks).encode()).hexdigest()
        if digest in seen:
            exact += 1
            continue
        sh = shingles(toks)
        duplicate = False
        for other in kept_shingles:
            # Jaccard >= t needs the smaller set to be at least t times the larger one.
            small, large = sorted((len(sh), len(other)))
            if large and small / large < threshold:
                continue
            if len(sh & other) / len(sh | other) >= threshold:
                duplicate = True
                break
        if duplicate:
            near += 1
            continue
        seen.add(digest)
        kept.append(s)
        kept_shingles.append(sh)
    return kept, {"exact_duplicates": exact, "near_duplicates": near}


def cohen_kappa(a: list[str], b: list[str]) -> float:
    n = len(a)
    if n == 0:
        return 1.0
    observed = sum(x == y for x, y in zip(a, b, strict=True)) / n
    ca, cb = Counter(a), Counter(b)
    expected = sum(ca[k] * cb[k] for k in ca) / (n * n)
    return 1.0 if expected == 1 else (observed - expected) / (1 - expected)


def agreement(samples: list[Sample]) -> dict:
    """Mean pairwise Cohen's kappa over samples that both annotators labelled (FR19.3)."""
    pairs: dict[tuple[str, str], tuple[list[str], list[str]]] = {}
    for s in samples:
        for x, y in combinations(sorted(s.annotations), 2):
            la, lb = pairs.setdefault((x, y), ([], []))
            la.append(s.annotations[x])
            lb.append(s.annotations[y])
    if not pairs:
        return {"annotator_pairs": 0, "mean_kappa": None}
    kappas = {f"{x}|{y}": round(cohen_kappa(a, b), 4) for (x, y), (a, b) in pairs.items()}
    return {
        "annotator_pairs": len(kappas),
        "kappa": kappas,
        "mean_kappa": round(sum(kappas.values()) / len(kappas), 4),
    }


def split_by_task(samples: list[Sample], seed: str = "codeaudit") -> dict[str, list[Sample]]:
    """FR19.4: each task goes to one set, chosen from a hash of its id (stable across runs)."""
    out: dict[str, list[Sample]] = {name: [] for name, _ in SPLITS}
    for s in samples:
        h = int(hashlib.sha256(f"{seed}:{s.task_id}".encode()).hexdigest()[:8], 16) / 0xFFFFFFFF
        edge = 0.0
        for name, share in SPLITS:
            edge += share
            if h <= edge or name == SPLITS[-1][0]:
                out[name].append(s)
                break
    return out


def build(samples: list[Sample], labels: list[dict], seed: str = "codeaudit") -> tuple[dict, dict]:
    allowed = set(label_names(labels))
    in_map = [s for s in samples if s.label in allowed]
    unverified = [s for s in in_map if s.annotations and s.label not in s.annotations.values()]
    verified = [s for s in in_map if s not in unverified]
    kept, dupes = deduplicate(verified)
    splits = split_by_task(kept, seed)
    report = {
        "input_samples": len(samples),
        "outside_label_map": len(samples) - len(in_map),
        "label_not_confirmed_by_annotators": len(unverified),
        **dupes,
        "agreement": agreement(in_map),
        "splits": {
            name: {
                "samples": len(items),
                "tasks": len({s.task_id for s in items}),
                "by_label": dict(Counter(s.label for s in items)),
            }
            for name, items in splits.items()
        },
    }
    return splits, report


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--input", required=True, help="candidate samples (JSONL)")
    p.add_argument("--labels", default=str(DEFAULT_LABELS))
    p.add_argument("--out", required=True, help="directory for train/validation/test.jsonl")
    p.add_argument("--seed", default="codeaudit")
    args = p.parse_args(argv)

    splits, report = build(read_samples(args.input), read_labels(args.labels), args.seed)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    for name, items in splits.items():
        write_samples(out / f"{name}.jsonl", items)
    (out / "dataset_report.json").write_text(json.dumps(report, indent=2))
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
