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
import json

from app.business.services.evaluation.dataset import prepare_dataset


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--input", required=True, help="candidate samples (JSONL)")
    p.add_argument("--labels", help="label map (default: pipeline/labels.json)")
    p.add_argument("--out", required=True, help="directory for train/validation/test.jsonl")
    p.add_argument("--seed", default="codeaudit")
    args = p.parse_args(argv)
    report = prepare_dataset(args.input, args.out, args.labels, args.seed)
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
