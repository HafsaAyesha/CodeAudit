"""Bounded code context for a fix request (FR18.1).

Only the finding's evidence, the code around it (its enclosing function, or a window of
whole statements), the file's imports and short excerpts of the definitions that code refers
to are sent. The whole repository is never sent.
"""

import ast
import re
from dataclasses import dataclass, field

from app.business.rules.catalogue import RULES_BY_ID
from app.business.services.analysis.index import RepositoryIndex
from app.persistence.database.models import Finding

MAX_REGION_LINES = 120
WINDOW = 12  # lines either side of a finding outside any function
LONG_FUNCTION_WINDOW = 25
MAX_DEFINITIONS = 6
MAX_DEFINITION_LINES = 30
MAX_IMPORT_LINES = 40
SECRET_RULES = {"CA-SEC-004"}
_STRING = re.compile(r"""(?:[rRbBuUfF]{0,2})("{3}|'{3}|"|')(?:\\.|(?!\1).)*?\1""")


class ContextError(Exception):
    """No bounded context can be built; the message becomes the card's failure reason."""


@dataclass
class Definition:
    name: str
    path: str
    start_line: int
    code: str


@dataclass
class FixContext:
    path: str
    region_start: int  # 1-based, inclusive
    region_end: int
    region_lines: list[str]  # as sent (secrets masked)
    original_region: list[str]  # as in the file
    imports: str
    definitions: list[Definition]
    evidence: dict
    secrets: dict[str, str] = field(default_factory=dict)  # placeholder -> original literal
    import_after_line: int = 0  # new imports are inserted after this line


def _span(node: ast.AST) -> tuple[int, int]:
    start = node.lineno  # type: ignore[attr-defined]
    for dec in getattr(node, "decorator_list", []) or []:
        start = min(start, dec.lineno)
    return start, node.end_lineno or node.lineno  # type: ignore[attr-defined]


def _smallest(tree: ast.Module, line: int, kinds: tuple[type, ...]) -> ast.AST | None:
    best, best_size = None, None
    for node in ast.walk(tree):
        if isinstance(node, kinds) and hasattr(node, "lineno"):
            start, end = _span(node)
            if start <= line <= end and (best_size is None or end - start < best_size):
                best, best_size = node, end - start
    return best


def _region(tree: ast.Module, n_lines: int, start: int, end: int) -> tuple[int, int]:
    func = _smallest(tree, start, (ast.FunctionDef, ast.AsyncFunctionDef))
    if func is not None:
        f_start, f_end = _span(func)
        if f_end - f_start + 1 <= MAX_REGION_LINES and end <= f_end:
            return f_start, f_end
        lo, hi = max(f_start, start - LONG_FUNCTION_WINDOW), min(f_end, end + LONG_FUNCTION_WINDOW)
    else:
        lo, hi = max(1, start - WINDOW), min(n_lines, end + WINDOW)
    # Never cut a statement in half at either edge of the window.
    for edge in (lo, hi):
        stmt = _smallest(tree, edge, (ast.stmt,))
        if stmt is not None:
            s, e = _span(stmt)
            if e - s + 1 <= MAX_REGION_LINES:
                lo, hi = min(lo, s), max(hi, e)
    return lo, min(hi, n_lines)


def _import_block(tree: ast.Module, lines: list[str]) -> tuple[str, int]:
    """The file's top-level imports (read-only context) and the line new imports go after."""
    last = 0
    first_stmt = tree.body[0] if tree.body else None
    if (
        isinstance(first_stmt, ast.Expr)
        and isinstance(first_stmt.value, ast.Constant)
        and isinstance(first_stmt.value.value, str)
    ):
        last = first_stmt.end_lineno or 0  # after the module docstring
    import_lines: list[str] = []
    for node in tree.body:
        if isinstance(node, ast.Import | ast.ImportFrom):
            last = max(last, node.end_lineno or node.lineno)
            import_lines.extend(lines[node.lineno - 1 : (node.end_lineno or node.lineno)])
        if node.lineno > 200:
            break
    return "\n".join(import_lines[:MAX_IMPORT_LINES]), last


def _top_level_defs(tree: ast.Module) -> dict[str, ast.AST]:
    out: dict[str, ast.AST] = {}
    for node in tree.body:
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            out.setdefault(node.name, node)
        elif isinstance(node, ast.Assign):
            for t in node.targets:
                if isinstance(t, ast.Name):
                    out.setdefault(t.id, node)
    return out


def _excerpt(source: str, node: ast.AST) -> tuple[int, str]:
    lines = source.splitlines()
    start, end = _span(node)
    stop = min(end, start + MAX_DEFINITION_LINES - 1)
    code = "\n".join(lines[start - 1 : stop])
    if stop < end:
        code += "\n    ..."
    return start, code


def _definitions(
    index: RepositoryIndex, path: str, tree: ast.Module, lo: int, hi: int
) -> list[Definition]:
    used: list[str] = []
    for node in ast.walk(tree):
        line = getattr(node, "lineno", None)
        if line is None or not lo <= line <= hi:
            continue
        if isinstance(node, ast.Name) and node.id not in used:
            used.append(node.id)
    local = _top_level_defs(tree)
    module = index.by_path[path]
    imported: dict[str, str] = {}  # name -> repository module
    for imp in module.imports:
        if imp.type_only:
            continue
        for name in imp.names:
            target = f"{imp.module}.{name}" if imp.module else name
            if target not in index.modules and imp.module in index.modules:
                imported.setdefault(name, imp.module)
    out: list[Definition] = []
    for name in used:
        if len(out) >= MAX_DEFINITIONS:
            break
        node = local.get(name)
        if node is not None:
            s, e = _span(node)
            if s >= lo and e <= hi:
                continue  # already in the region
            start, code = _excerpt(index.sources[path], node)
            out.append(Definition(name, path, start, code))
            continue
        mod_name = imported.get(name)
        if mod_name:
            other = index.modules[mod_name]
            other_tree = index.trees.get(other.path)
            node = _top_level_defs(other_tree).get(name) if other_tree else None
            if node is not None:
                start, code = _excerpt(index.sources[other.path], node)
                out.append(Definition(name, other.path, start, code))
    return out


def _mask_secrets(
    lines: list[str], region_start: int, start: int, end: int
) -> tuple[list[str], dict[str, str]]:
    """Replace string literals on the finding's lines with placeholders, so a hardcoded
    secret is never sent to the provider. They are put back in the returned code."""
    secrets: dict[str, str] = {}
    out = list(lines)
    for i in range(max(start, region_start), end + 1):
        idx = i - region_start
        if not 0 <= idx < len(out):
            continue

        def repl(m: re.Match) -> str:
            key = f"__CODEAUDIT_SECRET_{len(secrets) + 1}__"
            secrets[key] = m.group(0)
            return f'"{key}"'

        out[idx] = _STRING.sub(repl, out[idx])
    return out, secrets


def build(index: RepositoryIndex, finding: Finding, evidence: dict) -> FixContext:
    if not finding.file_path or not finding.line_start:
        raise ContextError("This finding has no single code location, so no fix can be generated.")
    path = finding.file_path
    tree = index.trees.get(path)
    source = index.sources.get(path)
    if tree is None or source is None:
        raise ContextError("The file of this finding could not be read from the scanned code.")
    lines = source.splitlines()
    start = finding.line_start
    end = max(start, finding.line_end or start)
    if start > len(lines):
        raise ContextError("The finding's location is outside the scanned file.")
    end = min(end, len(lines))
    lo, hi = _region(tree, len(lines), start, end)
    original = lines[lo - 1 : hi]
    sent, secrets = (
        _mask_secrets(original, lo, start, end)
        if finding.rule_id in SECRET_RULES
        else (list(original), {})
    )
    imports, import_after = _import_block(tree, lines)
    rule = RULES_BY_ID.get(finding.rule_id)
    ev = {
        "rule_id": finding.rule_id,
        "rule_name": rule.name if rule else finding.rule_id,
        "severity": finding.severity,
        "category": finding.category,
        "message": finding.message,
        "file": path,
        "lines": f"{start}-{end}" if end != start else str(start),
    }
    for k, v in (evidence or {}).items():
        if k in ("snippet", "code") or v in (None, "", [], {}):
            continue
        ev.setdefault(k, v)
    return FixContext(
        path=path,
        region_start=lo,
        region_end=hi,
        region_lines=sent,
        original_region=original,
        imports=imports,
        definitions=_definitions(index, path, tree, lo, hi),
        evidence=ev,
        secrets=secrets,
        import_after_line=import_after,
    )
