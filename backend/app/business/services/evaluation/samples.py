"""Label keys and sample preparation shared by dataset building, training and evaluation."""

from app.business.entities.evaluation import NO_DEFECT, Sample
from app.business.services.analysis.ml_preprocess import Prepared, extract_functions, prepare


def label_names(labels: list[dict]) -> list[str]:
    """Class keys in label-map order: the rule id, or NO_DEFECT for the no-defect class."""
    return [item["rule_id"] or NO_DEFECT for item in labels]


def to_prepared(sample: Sample) -> Prepared:
    """A sample's code is one function; prepare it exactly as the runtime does."""
    found = extract_functions(sample.code, sample.id)
    if not found:
        raise ValueError(f"sample {sample.id} has no function")
    fn = found[0]
    return prepare(fn.code, fn.docstring)
