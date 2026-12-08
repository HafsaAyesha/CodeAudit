"""The four analysis modules, by id."""

from app.business.rules.catalogue import ANALYSERS
from app.business.services.analysis.analysers.architecture import ArchitectureAnalyser
from app.business.services.analysis.analysers.ml import MLAnalyser
from app.business.services.analysis.analysers.se_standards import SEStandardsAnalyser
from app.business.services.analysis.analysers.static import StaticAnalyser
from app.business.services.analysis.base import Analyser

_ANALYSERS: dict[str, Analyser] = {}


def register(analyser: Analyser) -> Analyser:
    _ANALYSERS[analyser.id] = analyser
    return analyser


for _analyser in (StaticAnalyser(), MLAnalyser(), ArchitectureAnalyser(), SEStandardsAnalyser()):
    register(_analyser)


def get_analyser(analyser_id: str) -> Analyser | None:
    return _ANALYSERS.get(analyser_id)


def availability() -> dict[str, tuple[bool, str | None]]:
    """For each analyser id: (available, reason if not)."""
    out = {}
    for a in ANALYSERS:
        analyser = _ANALYSERS.get(a)
        out[a] = analyser.available() if analyser else (False, "Not installed on this server.")
    return out
