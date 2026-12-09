"""The exported model's manifest and the predictor built on it (FR14.1, FR14.3, FR19.6).

An export is a directory holding ``manifest.json``, the Hugging Face tokenizer files and the
fine-tuned weights. The manifest names the label map, the calibrated threshold and the
preprocessing version. The classifier refuses an export whose preprocessing version differs
from this server's (CON-5) or whose labels are not ML rules in the catalogue. Reading the files
and running the network are persistence concerns (``app.persistence.ml``).
"""

from collections.abc import Sequence
from dataclasses import dataclass
from functools import lru_cache

from app.business.rules.catalogue import RULES_BY_ID, SEVERITIES
from app.business.services.analysis.ml_preprocess import (
    PREPROCESSING_VERSION,
    Encoded,
    Prepared,
    encode,
)
from app.persistence.ml import manifest as model_files
from app.persistence.ml import model as runtime

FORMAT_VERSION = 1


class ManifestError(ValueError):
    """The export cannot be used; the message says why, in words for the scan dialog."""


@dataclass(frozen=True)
class Label:
    index: int
    rule_id: str | None  # None for the no-defect class
    name: str
    severity: str | None  # default severity; project overrides still apply (FR17.1)

    @property
    def is_defect(self) -> bool:
        return self.rule_id is not None


@dataclass(frozen=True)
class Manifest:
    model_version: str
    preprocessing_version: str
    threshold: float
    labels: tuple[Label, ...]
    max_length: int
    max_dataflow: int
    max_doc: int
    metrics: dict

    def label(self, index: int) -> Label:
        return self.labels[index]


def load_manifest(model_dir: str) -> Manifest:
    try:
        data = model_files.read_manifest(model_dir)
    except model_files.ModelMissing as e:
        raise ManifestError("No trained model is installed on this server.") from e
    except model_files.ModelUnreadable as e:
        raise ManifestError(f"The model manifest cannot be read: {e}.") from e
    return parse_manifest(data)


def parse_manifest(data: dict) -> Manifest:
    if not isinstance(data, dict) or data.get("format_version") != FORMAT_VERSION:
        raise ManifestError("The model export uses an unsupported format.")
    version = data.get("preprocessing_version")
    if version != PREPROCESSING_VERSION:
        raise ManifestError(
            f"The model was trained with preprocessing {version!r}, but this server uses "
            f"{PREPROCESSING_VERSION!r}."
        )
    threshold = data.get("threshold")
    if not isinstance(threshold, int | float) or not 0 < threshold <= 1:
        raise ManifestError("The model manifest has no valid confidence threshold.")

    raw_labels = data.get("labels")
    if not isinstance(raw_labels, list) or len(raw_labels) < 2:
        raise ManifestError("The model manifest has no label map.")
    labels = []
    no_defect = 0
    for i, item in enumerate(raw_labels):
        rule_id = item.get("rule_id")
        severity = item.get("severity")
        if rule_id is None:
            no_defect += 1
        elif rule_id not in RULES_BY_ID or RULES_BY_ID[rule_id].analyser != "ML":
            raise ManifestError(f"The label map names an unknown ML rule {rule_id!r}.")
        if severity is not None and severity not in SEVERITIES:
            raise ManifestError(f"The label map has an unknown severity {severity!r}.")
        if item.get("index", i) != i:
            raise ManifestError("The label map's indices must be 0, 1, 2, ... in order.")
        name = item.get("name") or (RULES_BY_ID[rule_id].name if rule_id else "No defect")
        labels.append(Label(i, rule_id, name, severity))
    if no_defect != 1:
        raise ManifestError("The label map must have exactly one no-defect class.")

    max_length = int(data.get("max_length", 512))
    if max_length > 512:
        raise ManifestError("Inputs longer than 512 positions are not supported.")
    return Manifest(
        model_version=str(data.get("model_version", "")),
        preprocessing_version=version,
        threshold=float(threshold),
        labels=tuple(labels),
        max_length=max_length,
        max_dataflow=int(data.get("max_dataflow", 128)),
        max_doc=int(data.get("max_doc", 64)),
        metrics=data.get("metrics") or {},
    )


class Predictor:
    """Class probabilities per function sample, in label-map order."""

    def __init__(self, manifest: Manifest, classifier: runtime.Classifier):
        self.manifest = manifest
        self.classifier = classifier

    def encode(self, sample: Prepared) -> Encoded:
        m = self.manifest
        return encode(sample, self.classifier.tokenizer, m.max_length, m.max_dataflow, m.max_doc)

    def predict(self, samples: Sequence[Prepared]) -> list[list[float]]:
        return self.classifier.predict([self.encode(s) for s in samples])


def open_predictor(model_dir: str, threads: int = 0) -> Predictor:
    manifest = load_manifest(model_dir)
    classifier = runtime.load_classifier(model_dir, threads)
    if classifier.num_labels != len(manifest.labels):
        raise ValueError("The model's output size does not match its label map.")
    return Predictor(manifest, classifier)


@lru_cache(maxsize=1)
def load_predictor(model_dir: str, threads: int = 0) -> Predictor:
    """The worker loads the model once and keeps it for later scans."""
    return open_predictor(model_dir, threads)
