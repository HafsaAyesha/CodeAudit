"""SE Standards module (Module 11, FR16): size, nesting, complexity, documentation, duplicates,
unused code, naming and PEP 8 layout, using the project's quality thresholds.

Radon, Vulture and pycodestyle are used as libraries on the sources already in the index; they
parse code but never import or run it.
"""

import ast
import hashlib
import re
from collections import defaultdict

import pycodestyle
from radon.complexity import cc_visit
from vulture import Vulture

from app.business.rules.registry import register
from app.business.services.analysis.base import (
    Analyser,
    AnalyserResult,
    AnalysisContext,
    RawFinding,
)

NESTING_NODES = (
    ast.If,
    ast.For,
    ast.AsyncFor,
    ast.While,
    ast.With,
    ast.AsyncWith,
    ast.Try,
    ast.Match,
)
CLASS_RE = re.compile(r"^_*[A-Z][A-Za-z0-9]*$")
FUNC_RE = re.compile(r"^_*[a-z][a-z0-9_]*$")
NAMING_EXEMPT = re.compile(r"^(visit_|depart_|setUp|tearDown|asyncSetUp|asyncTearDown)")
MAX_LINE_LENGTH = 99  # PEP 8 allows teams to agree on up to 99 characters
STYLE_LINES_KEPT = 20
VULTURE_TYPES = {
    "function": "CA-SE-008",
    "method": "CA-SE-008",
    "class": "CA-SE-008",
    "variable": "CA-SE-008",
    "property": "CA-SE-008",
    "import": "CA-SE-009",
}


class SEStandardsAnalyser(Analyser):
    id = "SE_STANDARDS"
    version = "1.0"

    def run(self, ctx: AnalysisContext) -> AnalyserResult:
        t = ctx.thresholds
        findings: list[RawFinding] = []

        def add(rule_id, path, start, end, message, anchor, **evidence):
            if not ctx.rule_enabled(rule_id):
                return
            evidence.setdefault("snippet", ctx.snippet(path, start, min(end or start, start + 8)))
            findings.append(
                RawFinding(rule_id, path, start, end, message, anchor, evidence=evidence)
            )

        for path in ctx.target_files:
            module = ctx.index.by_path[path]
            tree = ctx.index.trees[path]

            # CA-SE-001 / 002 / 003: size limits.
            for f in module.functions:
                length = f.end_lineno - f.lineno + 1
                if length > t["max_function_lines"]:
                    add(
                        "CA-SE-001",
                        path,
                        f.lineno,
                        f.end_lineno,
                        f"{f.qualname}() is {length} lines long (limit {t['max_function_lines']}).",
                        f"func|{f.qualname}",
                        length=length,
                        limit=t["max_function_lines"],
                    )
            for c in module.classes:
                length = c.end_lineno - c.lineno + 1
                if length > t["max_class_lines"]:
                    add(
                        "CA-SE-002",
                        path,
                        c.lineno,
                        c.end_lineno,
                        f"Class {c.qualname} is {length} lines long "
                        f"(limit {t['max_class_lines']}).",
                        f"class|{c.qualname}",
                        length=length,
                        limit=t["max_class_lines"],
                    )
            if module.line_count > t["max_module_lines"]:
                add(
                    "CA-SE-003",
                    path,
                    1,
                    None,
                    f"Module is {module.line_count} lines long (limit {t['max_module_lines']}).",
                    "module",
                    length=module.line_count,
                    limit=t["max_module_lines"],
                )

            # CA-SE-004: nesting depth per function.
            for node in ast.walk(tree):
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    depth, deepest = _max_depth(node.body, 0)
                    if depth > t["max_nesting"] and deepest is not None:
                        qual = ctx.enclosing_symbol(path, node.lineno) or node.name
                        add(
                            "CA-SE-004",
                            path,
                            deepest.lineno,
                            deepest.lineno,
                            f"{qual}() nests blocks {depth} levels deep "
                            f"(limit {t['max_nesting']}).",
                            f"func|{qual}",
                            depth=depth,
                            limit=t["max_nesting"],
                        )

            # CA-SE-005: cyclomatic complexity (Radon).
            for block in _complexity_blocks(ctx.index.sources[path]):
                if block.complexity > t["max_complexity"]:
                    name = getattr(block, "fullname", block.name)
                    add(
                        "CA-SE-005",
                        path,
                        block.lineno,
                        block.lineno,
                        f"{name}() has cyclomatic complexity {block.complexity} "
                        f"(limit {t['max_complexity']}).",
                        f"func|{name}",
                        complexity=block.complexity,
                        limit=t["max_complexity"],
                    )

            # CA-SE-006: docstrings.
            required = set(t.get("docstrings_required", []))
            if "MODULE" in required and not module.has_docstring and module.line_count > 0:
                add("CA-SE-006", path, 1, 1, "Module has no docstring.", "doc|module")
            for c in module.classes:
                if "CLASS" in required and not c.has_docstring:
                    add(
                        "CA-SE-006",
                        path,
                        c.lineno,
                        c.lineno,
                        f"Class {c.qualname} has no docstring.",
                        f"doc|{c.qualname}",
                    )
            for f in module.functions:
                if f.has_docstring or f.name.startswith("_"):
                    continue
                kind = "METHOD" if f.is_method else "PUBLIC_FUNCTION"
                nested = not f.is_method and "." in f.qualname
                if kind in required and not nested:
                    label = "Method" if f.is_method else "Function"
                    add(
                        "CA-SE-006",
                        path,
                        f.lineno,
                        f.lineno,
                        f"{label} {f.qualname}() has no docstring.",
                        f"doc|{f.qualname}",
                    )

            # CA-SE-010: naming.
            for c in module.classes:
                if not CLASS_RE.match(c.name):
                    add(
                        "CA-SE-010",
                        path,
                        c.lineno,
                        c.lineno,
                        f"Class name {c.name} should use CapWords.",
                        f"name|{c.qualname}",
                    )
            for f in module.functions:
                dunder = f.name.startswith("__") and f.name.endswith("__")
                if not dunder and not FUNC_RE.match(f.name) and not NAMING_EXEMPT.match(f.name):
                    add(
                        "CA-SE-010",
                        path,
                        f.lineno,
                        f.lineno,
                        f"Function name {f.name} should be lower_case_with_underscores.",
                        f"name|{f.qualname}",
                    )

            # CA-SE-012: wildcard imports (allowed in __init__.py for re-exports).
            if not path.endswith("__init__.py"):
                for node in ast.walk(tree):
                    if isinstance(node, ast.ImportFrom) and any(a.name == "*" for a in node.names):
                        mod = "." * node.level + (node.module or "")
                        add(
                            "CA-SE-012",
                            path,
                            node.lineno,
                            node.lineno,
                            f"from {mod} import * hides which names are used.",
                            f"star|{mod}",
                        )

            # CA-SE-011: PEP 8 layout, one finding per file and error code.
            if ctx.rule_enabled("CA-SE-011"):
                for code, hits in _style(path, ctx.index.sources[path]).items():
                    first_line, text = hits[0]
                    more = f" ({len(hits)} places)" if len(hits) > 1 else ""
                    add(
                        "CA-SE-011",
                        path,
                        first_line,
                        first_line,
                        f"{code} {text}{more}.",
                        f"style|{code}",
                        code=code,
                        count=len(hits),
                        lines=[line for line, _ in hits[:STYLE_LINES_KEPT]],
                    )

        if ctx.rule_enabled("CA-SE-007"):
            for item in _duplicates(ctx, t["min_duplicate_lines"]):
                add(*item[:6], **item[6])
        if ctx.rule_enabled("CA-SE-008") or ctx.rule_enabled("CA-SE-009"):
            for item in _unused(ctx):
                add(*item)

        return AnalyserResult(findings, list(ctx.target_files))


def _max_depth(body: list[ast.stmt], depth: int) -> tuple[int, ast.AST | None]:
    best, where = depth, None
    for stmt in body:
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            continue
        inner_depth = depth + 1 if isinstance(stmt, NESTING_NODES) else depth
        children: list[list[ast.stmt]] = []
        for name in ("body", "orelse", "finalbody"):
            block = getattr(stmt, name, None)
            if isinstance(block, list):
                children.append(block)
        for handler in getattr(stmt, "handlers", []):
            children.append(handler.body)
        for case in getattr(stmt, "cases", []):
            children.append(case.body)
        if isinstance(stmt, NESTING_NODES) and inner_depth > best:
            best, where = inner_depth, stmt
        for block in children:
            d, w = _max_depth(block, inner_depth)
            if d > best:
                best, where = d, w
    return best, where


def _complexity_blocks(source: str):
    try:
        blocks = cc_visit(source)
    except (SyntaxError, ValueError, RecursionError):
        return []
    out = []
    for block in blocks:
        out.append(block)
        out.extend(getattr(block, "methods", []))  # radon nests methods inside classes
    return [b for b in out if getattr(b, "letter", "") in ("F", "M")]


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


_STYLE = pycodestyle.StyleGuide(
    quiet=True, max_line_length=MAX_LINE_LENGTH, config_file=False, parse_argv=False
)


def _style(path: str, source: str) -> dict[str, list[tuple[int, str]]]:
    report = _Collect(_STYLE.options)
    lines = source.splitlines(keepends=True)
    try:
        pycodestyle.Checker(path, lines=lines, options=_STYLE.options, report=report).check_all()
    except (SyntaxError, ValueError, IndexError):
        return {}
    return dict(report.hits)


def _meaningful_lines(source: str, tree: ast.Module) -> list[tuple[int, str]]:
    doc_lines: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            body = node.body
            first = body[0] if body else None
            if (
                isinstance(first, ast.Expr)
                and isinstance(first.value, ast.Constant)
                and isinstance(first.value.value, str)
            ):
                doc_lines.update(range(body[0].lineno, (body[0].end_lineno or 0) + 1))
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            doc_lines.update(range(node.lineno, (node.end_lineno or node.lineno) + 1))
    out = []
    for no, raw in enumerate(source.splitlines(), start=1):
        text = re.sub(r"\s+", " ", raw).strip()
        if no in doc_lines or len(text) < 4 or text.startswith("#"):
            continue
        out.append((no, text))
    return out


def _duplicates(ctx: AnalysisContext, k: int):
    """CA-SE-007: windows of k meaningful lines that appear more than once."""
    windows: dict[str, list[tuple[str, int, int]]] = defaultdict(list)
    lines_by_path: dict[str, list[tuple[int, str]]] = {}
    for path in ctx.index.parsed_paths:
        lines = _meaningful_lines(ctx.index.sources[path], ctx.index.trees[path])
        lines_by_path[path] = lines
        for i in range(len(lines) - k + 1):
            chunk = lines[i : i + k]
            digest = hashlib.sha1("\n".join(t for _, t in chunk).encode()).hexdigest()
            windows[digest].append((path, i, i + k - 1))
    # Mark the lines of each file that belong to a repeated window, remembering one partner.
    marked: dict[str, dict[int, tuple[str, int, str]]] = defaultdict(dict)
    for digest, places in windows.items():
        if len(places) < 2:
            continue
        for idx, (path, a, b) in enumerate(places):
            other_path, other_a, _ = places[1 if idx == 0 else 0]
            other_line = lines_by_path[other_path][other_a][0]
            for j in range(a, b + 1):
                marked[path].setdefault(j, (other_path, other_line, digest))
    targets = set(ctx.target_files)
    for path, positions in marked.items():
        if path not in targets:
            continue
        lines = lines_by_path[path]
        run: list[int] = []
        for j in sorted(positions) + [None]:
            if j is not None and (not run or j == run[-1] + 1):
                run.append(j)
                continue
            if len(run) >= k:
                start, end = lines[run[0]][0], lines[run[-1]][0]
                other_path, other_line, digest = positions[run[0]]
                where = "elsewhere in this file" if other_path == path else other_path
                yield (
                    "CA-SE-007",
                    path,
                    start,
                    end,
                    f"Lines {start}–{end} duplicate code at {where} line {other_line}.",
                    f"dup|{digest}",
                    {"duplicate_of": {"file": other_path, "line": other_line}, "length": len(run)},
                )
            run = [j] if j is not None else []


def _unused(ctx: AnalysisContext):
    v = Vulture()
    for path in ctx.index.parsed_paths:
        v.scan(ctx.index.sources[path], filename=path)
    targets = set(ctx.target_files)
    for item in v.get_unused_code(min_confidence=60):
        path = str(item.filename)
        rule = VULTURE_TYPES.get(item.typ)
        if not rule or path not in targets:
            continue
        if rule == "CA-SE-009" and path.endswith("__init__.py"):
            continue  # imports in __init__.py are usually re-exports
        if item.name.startswith("test") and "test" in path.rsplit("/", 1)[-1]:
            continue
        yield (
            rule,
            path,
            item.first_lineno,
            item.last_lineno,
            f"{item.message} ({item.confidence}% confidence).",
            f"{item.typ}|{item.name}",
        )


register(SEStandardsAnalyser())
