"""Fine-tuning and calibrating the ML Defect Classifier (Module 10, FR19.5, FR19.6).

Each epoch is scored by validation macro F1 after threshold calibration; the best epoch is
exported with a manifest the runtime accepts (CON-5)."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from app.business.services.analysis.ml_model import FORMAT_VERSION, parse_manifest
from app.business.services.analysis.ml_preprocess import PREPROCESSING_VERSION, encode
from app.business.services.evaluation.metrics import calibrate_threshold
from app.business.services.evaluation.samples import label_names, to_prepared
from app.persistence.filesystem import datasets
from app.persistence.ml import training
from app.persistence.ml.manifest import MANIFEST_NAME

BASE_MODEL = "microsoft/graphcodebert-base"


@dataclass
class TrainingOptions:
    data: str
    out: str
    labels: str | None = None
    base_model: str = BASE_MODEL
    model_version: str = ""
    epochs: int = 5
    batch_size: int = 8
    lr: float = 2e-5
    max_length: int = 512
    max_dataflow: int = 128
    max_doc: int = 64
    seed: int = 42
    progress: Callable[[dict], None] | None = None  # called after each epoch


def train_model(o: TrainingOptions) -> dict:
    """Train, keep the best epoch, export the model and its manifest. Returns the manifest."""
    labels = datasets.read_labels(o.labels or datasets.DEFAULT_LABELS)
    keys = label_names(labels)
    index = {k: i for i, k in enumerate(keys)}
    data = Path(o.data)
    train_set = datasets.read_samples(data / "train.jsonl")
    val_set = datasets.read_samples(data / "validation.jsonl")
    train_x = [to_prepared(s) for s in train_set]
    train_y = [index[s.label] for s in train_set]
    val_x = [to_prepared(s) for s in val_set]
    val_gold = [s.label for s in val_set]
    limits = (o.max_length, o.max_dataflow, o.max_doc)

    history: list[dict] = []
    best: dict = {}

    def score_epoch(epoch: int, loss: float, predict) -> float:
        threshold, val_report = calibrate_threshold(predict(val_x), val_gold, keys)
        history.append(
            {"epoch": epoch, "loss": round(loss, 4),
             "validation_macro_f1": val_report["macro_f1"], "threshold": threshold}
        )  # fmt: skip
        if o.progress:
            o.progress(history[-1])
        if val_report["macro_f1"] > best.get("macro_f1", -1.0):
            best.update(macro_f1=val_report["macro_f1"], threshold=threshold, report=val_report)
        return val_report["macro_f1"]

    model = training.fine_tune(
        o.base_model,
        len(keys),
        train_x,
        train_y,
        lambda sample, tokenizer: encode(sample, tokenizer, *limits),
        epochs=o.epochs,
        batch_size=o.batch_size,
        lr=o.lr,
        seed=o.seed,
        score_epoch=score_epoch,
    )
    out = datasets.make_dir(o.out)
    model.save(out)
    manifest = {
        "format_version": FORMAT_VERSION,
        "model_version": o.model_version or datetime.now(UTC).strftime("%Y%m%d-%H%M"),
        "base_model": o.base_model,
        "preprocessing_version": PREPROCESSING_VERSION,
        "threshold": best["threshold"],
        "labels": labels,
        "max_length": o.max_length,
        "max_dataflow": o.max_dataflow,
        "max_doc": o.max_doc,
        "metrics": {"validation": best["report"]},
        "training": {
            "samples": len(train_x),
            "epochs": o.epochs,
            "learning_rate": o.lr,
            "batch_size": o.batch_size,
            "seed": o.seed,
            "history": history,
            "finished_at": datetime.now(UTC).isoformat(),
        },
    }
    parse_manifest(manifest)  # the runtime must accept what we write
    datasets.write_json(out / MANIFEST_NAME, manifest)
    return manifest
