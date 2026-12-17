"""Common analyser interface (SDS 3.4.1: abstract Analyser specialised by four modules)."""

import ast
import hashlib
import json
import re
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path

from app.business.rules.catalogue import RULES_BY_ID, effective_rule
from app.business.services.analysis.index import RepositoryIndex


@dataclass
class RawFinding:
    """One analyser result before aggregation (FR17.1 normalises these)."""

    rule_id: str
    file_path: str
    line_start: int | None
    line_end: int | None
    message: str
    # A location-independent key so the finding keeps its identity when lines move: usually
    # the enclosing symbol and the normalised code of the offending line.
    anchor: str
    evidence: dict = field(default_factory=dict)
    confidence: float | None = None
    # The ML label map's default severity, used when the project has no override (FR14.4).
    default_severity: str | None = None


@dataclass
class AnalysisContext:
    root: Path
    index: RepositoryIndex
    # Files to report on, set by M7: all target files for a full scan, only changed files for
    # a diff-aware scan. A tuple, so no analyser can change what the next one reads. M5's
    # index is the repository-wide context and still covers every file.
    target_files: tuple[str, ...]
    rule_settings: dict
    thresholds: dict
    architecture: dict  # {"layers": [{"name", "paths"}], "allowed": [[from, to]]}
    # time.monotonic() value after which the scan is out of time, or None for no limit (fix
    # validation and offline evaluation). Analysers that start tools bound them by it.
    deadline: float | None = None

    def rule_enabled(self, rule_id: str) -> bool:
        return effective_rule(rule_id, self.rule_settings)[0]

    def line(self, rel_path: str, lineno: int | None) -> str:
        if not lineno:
            return ""
        lines = self.index.sources.get(rel_path, "").splitlines()
        return lines[lineno - 1] if 0 < lineno <= len(lines) else ""

    def snippet(self, rel_path: str, start: int | None, end: int | None, context: int = 2) -> dict:
        """Code excerpt for evidence: a few lines around the finding."""
        if not start:
            return {}
        lines = self.index.sources.get(rel_path, "").splitlines()
        first = max(1, start - context)
        last = min(len(lines), (end or start) + context)
        return {"start_line": first, "code": "\n".join(lines[first - 1 : last])}

    def enclosing_symbol(self, rel_path: str, lineno: int | None) -> str:
        module = self.index.by_path.get(rel_path)
        if not module or not lineno:
            return ""
        best = ""
        best_span = None
        for item in [*module.functions, *module.classes]:
            if item.lineno <= lineno <= item.end_lineno:
                span = item.end_lineno - item.lineno
                if best_span is None or span < best_span:
                    best, best_span = item.qualname, span
        return best


@dataclass
class AnalyserResult:
    findings: list[RawFinding]
    covered_files: list[str]  # files this analyser actually analysed


class Analyser(ABC):
    id: str
    version: str = "1.0"

    def available(self) -> tuple[bool, str | None]:
        """Whether this analyser can run on this server, and why not."""
        return True, None

    @abstractmethod
    def run(self, ctx: AnalysisContext) -> AnalyserResult: ...


def normalise_code(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def anchor_for(ctx: AnalysisContext, rel_path: str, lineno: int | None, extra: str = "") -> str:
    """Stable anchor: enclosing symbol + normalised offending line (+ rule-specific detail)."""
    return "|".join(
        [ctx.enclosing_symbol(rel_path, lineno), normalise_code(ctx.line(rel_path, lineno)), extra]
    )


def config_hash(value: object) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, default=str).encode()).hexdigest()[:16]


def rule_name(rule_id: str) -> str:
    return RULES_BY_ID[rule_id].name


def node_lines(node: ast.AST) -> tuple[int | None, int | None]:
    return getattr(node, "lineno", None), getattr(node, "end_lineno", None)
