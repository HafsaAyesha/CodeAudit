"""ML Classifier module (Module 9, FR14).

The GraphCodeBERT classifier needs a fine-tuned model. None is installed yet, so the module
registers as unavailable and the Start Scan dialog shows it disabled. Milestone 10 adds the
inference code that loads a model when one is configured.
"""

from app.analysis.base import Analyser, AnalyserResult, AnalysisContext
from app.analysis.registry import register


class MLAnalyser(Analyser):
    id = "ML"
    version = "0.0"

    def available(self) -> tuple[bool, str | None]:
        return False, "No trained model is installed on this server."

    def run(self, ctx: AnalysisContext) -> AnalyserResult:
        raise RuntimeError("No trained model is installed on this server.")


register(MLAnalyser())
