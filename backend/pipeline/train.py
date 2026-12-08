"""Fine-tune, calibrate and export the classifier (FR19.5, FR19.6).

Starts from microsoft/graphcodebert-base (or a local copy), trains on train.jsonl, keeps the
epoch with the best validation macro F1, calibrates the threshold on the validation set and
writes an export the runtime classifier loads with ``ML_MODEL_DIR`` (FR14.1).
"""

import argparse
import json
import random
import time
from datetime import UTC, datetime
from pathlib import Path

from app.business.services.analysis.ml_model import FORMAT_VERSION, parse_manifest
from app.business.services.analysis.ml_preprocess import (
    PREPROCESSING_VERSION,
    Prepared,
    extract_functions,
    prepare,
)
from app.persistence.ml.manifest import MANIFEST_NAME
from pipeline.common import DEFAULT_LABELS, Sample, label_names, read_labels, read_samples
from pipeline.metrics import calibrate_threshold

BASE_MODEL = "microsoft/graphcodebert-base"


def to_prepared(sample: Sample) -> Prepared:
    """A sample's code is one function; prepare it exactly as the runtime does."""
    found = extract_functions(sample.code, sample.id)
    if not found:
        raise ValueError(f"sample {sample.id} has no function")
    fn = found[0]
    return prepare(fn.code, fn.docstring)


def predict_probabilities(model, tokenizer, prepared, limits, batch_size=16):
    import torch

    from app.business.services.analysis.ml_preprocess import encode
    from app.persistence.ml.model import forward

    model.eval()
    out = []
    with torch.inference_mode():
        for i in range(0, len(prepared), batch_size):
            batch = [encode(p, tokenizer, *limits) for p in prepared[i : i + batch_size]]
            out.extend(torch.softmax(forward(model, batch), dim=-1).tolist())
    return out


def train(args) -> dict:
    import torch
    from transformers import AutoTokenizer, RobertaForSequenceClassification

    from app.business.services.analysis.ml_preprocess import encode
    from app.persistence.ml.model import forward

    random.seed(args.seed)
    torch.manual_seed(args.seed)
    labels = read_labels(args.labels)
    keys = label_names(labels)
    index = {k: i for i, k in enumerate(keys)}
    data = Path(args.data)
    train_set = read_samples(data / "train.jsonl")
    val_set = read_samples(data / "validation.jsonl")
    train_x = [to_prepared(s) for s in train_set]
    train_y = [index[s.label] for s in train_set]
    val_x = [to_prepared(s) for s in val_set]
    val_gold = [s.label for s in val_set]
    limits = (args.max_length, args.max_dataflow, args.max_doc)

    tokenizer = AutoTokenizer.from_pretrained(args.base_model)
    model = RobertaForSequenceClassification.from_pretrained(
        args.base_model, num_labels=len(keys), ignore_mismatched_sizes=True
    )
    optimiser = torch.optim.AdamW(model.parameters(), lr=args.lr, weight_decay=0.01)
    steps = args.epochs * ((len(train_x) + args.batch_size - 1) // args.batch_size)
    scheduler = torch.optim.lr_scheduler.LambdaLR(
        optimiser, lambda step: max(0.0, 1 - step / max(1, steps))
    )
    loss_fn = torch.nn.CrossEntropyLoss()

    best_f1, best_state, history = -1.0, None, []
    for epoch in range(1, args.epochs + 1):
        model.train()
        order = list(range(len(train_x)))
        random.shuffle(order)
        total = 0.0
        for i in range(0, len(order), args.batch_size):
            idx = order[i : i + args.batch_size]
            batch = [encode(train_x[j], tokenizer, *limits) for j in idx]
            logits = forward(model, batch)
            loss = loss_fn(logits, torch.tensor([train_y[j] for j in idx]))
            optimiser.zero_grad()
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            optimiser.step()
            scheduler.step()
            total += loss.item() * len(idx)
        probs = predict_probabilities(model, tokenizer, val_x, limits)
        threshold, val_report = calibrate_threshold(probs, val_gold, keys)
        history.append(
            {"epoch": epoch, "loss": round(total / max(1, len(train_x)), 4),
             "validation_macro_f1": val_report["macro_f1"], "threshold": threshold}
        )  # fmt: skip
        print(json.dumps(history[-1]))
        if val_report["macro_f1"] > best_f1:
            best_f1 = val_report["macro_f1"]
            best_state = {k: v.detach().clone() for k, v in model.state_dict().items()}
            best = (threshold, val_report)

    model.load_state_dict(best_state)
    threshold, val_report = best
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    model.save_pretrained(out)
    tokenizer.save_pretrained(out)
    manifest = {
        "format_version": FORMAT_VERSION,
        "model_version": args.model_version or datetime.now(UTC).strftime("%Y%m%d-%H%M"),
        "base_model": args.base_model,
        "preprocessing_version": PREPROCESSING_VERSION,
        "threshold": threshold,
        "labels": labels,
        "max_length": args.max_length,
        "max_dataflow": args.max_dataflow,
        "max_doc": args.max_doc,
        "metrics": {"validation": val_report},
        "training": {
            "samples": len(train_x),
            "epochs": args.epochs,
            "learning_rate": args.lr,
            "batch_size": args.batch_size,
            "seed": args.seed,
            "history": history,
            "finished_at": datetime.now(UTC).isoformat(),
        },
    }
    parse_manifest(manifest)  # the runtime must accept what we write
    (out / MANIFEST_NAME).write_text(json.dumps(manifest, indent=2))
    return manifest


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--data", required=True, help="directory with train/validation.jsonl")
    p.add_argument("--out", required=True, help="export directory")
    p.add_argument("--labels", default=str(DEFAULT_LABELS))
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
    manifest = train(args)
    print(f"Exported {args.out} in {time.time() - start:.0f}s, threshold {manifest['threshold']}")


if __name__ == "__main__":
    main()
