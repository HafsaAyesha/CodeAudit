"""Third-party analysis libraries used in-process on source text: Radon (complexity),
pycodestyle (PEP 8 layout) and Vulture (unused code).

They only read the source strings they are given; nothing in the analysed repository is
imported or executed. Results are returned as plain data for the SE Standards analyser."""

from collections import defaultdict
from dataclasses import dataclass

import pycodestyle
from radon.complexity import cc_visit
from vulture import Vulture


@dataclass(frozen=True)
class ComplexityBlock:
    name: str
    lineno: int
    complexity: int


@dataclass(frozen=True)
class UnusedCode:
    filename: str
    typ: str
    name: str
    first_lineno: int
    last_lineno: int
    message: str
    confidence: int


def complexity_blocks(source: str) -> list[ComplexityBlock]:
    """Functions and methods with their cyclomatic complexity (empty if unparsable)."""
    try:
        blocks = cc_visit(source)
    except (SyntaxError, ValueError, RecursionError):
        return []
    out = []
    for block in blocks:
        out.append(block)
        out.extend(getattr(block, "methods", []))  # radon nests methods inside classes
    return [
        ComplexityBlock(getattr(b, "fullname", b.name), b.lineno, b.complexity)
        for b in out
        if getattr(b, "letter", "") in ("F", "M")
    ]


class _Collect(pycodestyle.BaseReport):
    def __init__(self, options):
        super().__init__(options)
        self.hits: dict[str, list[tuple[int, str]]] = defaultdict(list)

    def error(self, line_number, offset, text, check):
        code = text[:4]
        if self._ignore_code(code):
            return None
        self.hits[code].append((line_number, text[5:].strip()))
        return code


_STYLES: dict[int, pycodestyle.StyleGuide] = {}


def style_issues(path: str, source: str, max_line_length: int) -> dict[str, list[tuple[int, str]]]:
    """pycodestyle hits by code: (line, message)."""
    style = _STYLES.get(max_line_length)
    if style is None:
        style = _STYLES[max_line_length] = pycodestyle.StyleGuide(
            quiet=True, max_line_length=max_line_length, config_file=False, parse_argv=False
        )
    report = _Collect(style.options)
    lines = source.splitlines(keepends=True)
    try:
        pycodestyle.Checker(path, lines=lines, options=style.options, report=report).check_all()
    except (SyntaxError, ValueError, IndexError):
        return {}
    return dict(report.hits)


def unused_code(sources: dict[str, str], min_confidence: int) -> list[UnusedCode]:
    v = Vulture()
    for path, source in sources.items():
        v.scan(source, filename=path)
    return [
        UnusedCode(
            str(item.filename),
            item.typ,
            item.name,
            item.first_lineno,
            item.last_lineno,
            item.message,
            item.confidence,
        )
        for item in v.get_unused_code(min_confidence=min_confidence)
    ]
