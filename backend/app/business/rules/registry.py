"""The four analysis modules, by id. Analysers are registered as they are implemented."""

from app.business.services.analysis.base import Analyser

_ANALYSERS: dict[str, Analyser] = {}


def register(analyser: Analyser) -> Analyser:
    _ANALYSERS[analyser.id] = analyser
    return analyser


def get_analyser(analyser_id: str) -> Analyser | None:
    _load()
    return _ANALYSERS.get(analyser_id)


def availability() -> dict[str, tuple[bool, str | None]]:
    """For each analyser id: (available, reason if not)."""
    from app.business.rules.catalogue import ANALYSERS

    _load()
    out = {}
    for a in ANALYSERS:
        analyser = _ANALYSERS.get(a)
        out[a] = analyser.available() if analyser else (False, "Not installed on this server.")
    return out


_loaded = False


def _load() -> None:
    global _loaded
    if _loaded:
        return
    _loaded = True
    # Importing the modules registers them.
    from app.business.services.analysis import analysers  # noqa: F401
