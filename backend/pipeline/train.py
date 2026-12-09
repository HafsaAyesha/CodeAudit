"""Fine-tune, calibrate and export the classifier (FR19.5, FR19.6).

Starts from microsoft/graphcodebert-base (or a local copy), trains on train.jsonl, keeps the
epoch with the best validation macro F1, calibrates the threshold on the validation set and
writes an export the runtime classifier loads with ``ML_MODEL_DIR`` (FR14.1).
"""

import argparse
import json
import time

from app.business.services.evaluation.training import BASE_MODEL, TrainingOptions, train_model


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--data", required=True, help="directory with train/validation.jsonl")
    p.add_argument("--out", required=True, help="export directory")
    p.add_argument("--labels", help="label map (default: pipeline/labels.json)")
    p.add_argument("--base-model", default=BASE_MODEL)
    p.add_argument("--model-version", default="")
    p.add_argument("--epochs", type=int, default=5)
    p.add_argument("--batch-size", type=int, default=8)
    p.add_argument("--lr", type=float, default=2e-5)
    p.add_argument("--max-length", type=int, default=512)
    p.add_argument("--max-dataflow", type=int, default=128)
    p.add_argument("--max-doc", type=int, default=64)
    p.add_argument("--seed", type=int, default=42)
    args = p.parse_args(argv)
    start = time.time()
    options = TrainingOptions(
        data=args.data,
        out=args.out,
        labels=args.labels,
        base_model=args.base_model,
        model_version=args.model_version,
        epochs=args.epochs,
        batch_size=args.batch_size,
        lr=args.lr,
        max_length=args.max_length,
        max_dataflow=args.max_dataflow,
        max_doc=args.max_doc,
        seed=args.seed,
        progress=lambda epoch: print(json.dumps(epoch)),
    )
    manifest = train_model(options)
    print(f"Exported {args.out} in {time.time() - start:.0f}s, threshold {manifest['threshold']}")


if __name__ == "__main__":
    main()
