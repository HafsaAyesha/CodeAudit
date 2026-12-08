"""ML Defect Classifier module (Module 9, FR14).

Classifies each function of the target files into the semantic defect categories of the
exported GraphCodeBERT model, on CPU. The classifier is switched off until ``ML_MODEL_DIR``
points at an export whose preprocessing version matches this server (FR14.1); until then the
module reports itself unavailable with the reason and the Start Scan dialog shows it disabled.
"""

from app.business.rules.catalogue import DEFAULT_ML_THRESHOLD
from app.business.rules.registry import register
from app.business.services.analysis.base import (
    Analyser,
    AnalyserResult,
    AnalysisContext,
    RawFinding,
)
from app.business.services.analysis.ml_preprocess import Prepared, extract_functions, prepare
from app.core.config import get_settings
from app.persistence.ml.manifest import Manifest, ManifestError, load_manifest
from app.persistence.ml.model import Predictor, load_predictor, runtime_installed

NOT_INSTALLED = "No trained model is installed on this server."
NO_RUNTIME = "The ML runtime (PyTorch and Transformers) is not installed on this server."
EVIDENCE_LINES = 20


def installed_manifest() -> Manifest:
    """The configured export's manifest, or ManifestError with the reason it cannot be used."""
    model_dir = get_settings().ml_model_dir
    if not model_dir:
        raise ManifestError(NOT_INSTALLED)
    return load_manifest(model_dir)


def current_threshold() -> float:
    """The calibrated threshold of the installed model, shown read-only (FR5.10)."""
    try:
        return installed_manifest().threshold
    except ManifestError:
        return DEFAULT_ML_THRESHOLD


def get_predictor() -> Predictor:
    s = get_settings()
    return load_predictor(s.ml_model_dir, s.ml_threads)


class MLAnalyser(Analyser):
    id = "ML"
    version = "1.0"

    def available(self) -> tuple[bool, str | None]:
        try:
            installed_manifest()
        except ManifestError as e:
            return False, str(e)
        if not runtime_installed():
            return False, NO_RUNTIME
        return True, None

    def run(self, ctx: AnalysisContext) -> AnalyserResult:
        ok, reason = self.available()
        if not ok:
            raise RuntimeError(reason)
        predictor = get_predictor()
        manifest = predictor.manifest

        functions = []
        samples: list[Prepared] = []
        covered = []
        for rel in ctx.target_files:
            source = ctx.index.sources.get(rel)
            if source is None:
                continue
            covered.append(rel)
            for fn in extract_functions(source, rel):
                try:
                    samples.append(prepare(fn.code, fn.docstring))
                except (SyntaxError, ValueError):  # tokenize errors on odd source
                    continue
                functions.append(fn)

        findings = []
        probabilities = predictor.predict(samples) if samples else []
        for fn, probs in zip(functions, probabilities, strict=True):
            best = max(range(len(probs)), key=probs.__getitem__)
            label = manifest.label(best)
            confidence = probs[best]
            # FR14.5: the no-defect class and low-confidence predictions are not reported.
            if not label.is_defect or confidence < manifest.threshold:
                continue
            if not ctx.rule_enabled(label.rule_id):
                continue
            ranked = sorted(range(len(probs)), key=probs.__getitem__, reverse=True)[:3]
            findings.append(
                RawFinding(
                    rule_id=label.rule_id,
                    file_path=fn.file_path,
                    line_start=fn.lineno,
                    line_end=fn.end_lineno,
                    message=(
                        f"{label.name} predicted in {fn.qualname} ({confidence:.0%} confidence)."
                    ),
                    anchor=f"{fn.qualname}|ml",
                    evidence={
                        "function": fn.qualname,
                        "category": label.name,
                        "confidence": round(confidence, 3),
                        "threshold": manifest.threshold,
                        "model_version": manifest.model_version,
                        "top_predictions": [
                            {"category": manifest.label(i).name, "confidence": round(probs[i], 3)}
                            for i in ranked
                        ],
                        "snippet": ctx.snippet(
                            fn.file_path,
                            fn.lineno,
                            min(fn.end_lineno, fn.lineno + EVIDENCE_LINES - 1),
                            context=0,
                        ),
                    },
                    confidence=round(confidence, 3),
                    default_severity=label.severity,
                )
            )
        return AnalyserResult(findings=findings, covered_files=covered)


register(MLAnalyser())
