"""Repository Parser and Indexer (Module 5, FR11).

Parses Python files with the standard-library ast module (never importing or executing them)
and records modules, classes, functions, methods, imports and source locations, plus the
module dependency graph between repository modules.

Files are parsed with the Python 3.12 grammar (OE-10). Syntax from a newer Python version is a
parse failure (SRS Table 2.22), even when the worker runs a newer interpreter.
"""

import ast
import hashlib
import io
import re
import tokenize
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType

import networkx as nx

from app.persistence.filesystem import workspace as fs

PYTHON_GRAMMAR = (3, 12)  # OE-10: the Python 3.12 parser


@dataclass(frozen=True)
class FunctionInfo:
    name: str
    qualname: str  # dotted path inside the module, e.g. "Repo.get" for a method
    lineno: int
    end_lineno: int
    is_method: bool
    is_async: bool
    args: tuple[str, ...]
    has_docstring: bool


@dataclass(frozen=True)
class ClassInfo:
    name: str
    qualname: str
    lineno: int
    end_lineno: int
    bases: tuple[str, ...]
    has_docstring: bool


@dataclass(frozen=True)
class ImportInfo:
    module: str  # absolute dotted name as written or resolved from a relative import
    names: tuple[str, ...]  # names of `from module import ...`; empty for `import module`
    lineno: int
    level: int
    type_only: bool = False  # inside `if TYPE_CHECKING:`; never runs, so not a real dependency
    # (name, alias) for each aliased entry only: `import os.path as osp` gives
    # (("os.path", "osp"),), `from typing import Any as A` gives (("Any", "A"),).
    aliases: tuple[tuple[str, str], ...] = ()
    kind: str = "runtime"  # one of IMPORT_KINDS; see docs/module5-repository-index.md

    def __post_init__(self) -> None:
        # Keep the two fields in step: type_only is exactly kind == "type_only".
        if self.type_only:
            object.__setattr__(self, "kind", "type_only")
        elif self.kind == "type_only":
            object.__setattr__(self, "type_only", True)


# runtime: always runs on import, or when its function is called; conditional: inside a
# module- or class-level if/else or try/except; type_only: inside `if TYPE_CHECKING:`.
IMPORT_KINDS = ("runtime", "conditional", "type_only")
_TYPING_MODULES = ("typing", "typing_extensions")


SYMBOL_KINDS = ("variable", "constant", "class", "function", "import")
_CONSTANT = re.compile(r"^_*[A-Z][A-Z0-9_]*$")  # PEP 8 ALL_CAPS, e.g. MAX or API_URL


@dataclass(frozen=True)
class SymbolInfo:
    """A symbol: a name bound at module level. It is a variable, a constant (an ALL_CAPS
    variable), a class, a function, or an imported name (its alias when there is one).
    Names inside functions and classes are not symbols; classes, functions and methods are
    recorded separately with qualified names. Type-only imports and annotations without a
    value bind nothing at run time and are left out. A name bound twice keeps its first
    binding."""

    name: str
    kind: str  # one of SYMBOL_KINDS
    lineno: int


@dataclass(frozen=True)
class ModuleInfo:
    name: str
    path: str  # repository-relative POSIX path
    is_package: bool
    line_count: int
    sha1: str
    has_docstring: bool
    classes: tuple[ClassInfo, ...] = ()
    functions: tuple[FunctionInfo, ...] = ()  # functions and methods, nested ones too
    imports: tuple[ImportInfo, ...] = ()
    # The names of symbol_info, in order (see SymbolInfo for what a symbol is).
    symbols: tuple[str, ...] = ()
    symbol_info: tuple[SymbolInfo, ...] = ()


@dataclass(frozen=True)
class ParseFailure:
    path: str
    message: str
    line: int | None
    category: str = "syntax"  # one of FAILURE_CATEGORIES


# syntax: invalid Python; newer_syntax: valid only in a Python newer than 3.12 (detected only
# when the worker's interpreter is newer); encoding: cannot be decoded; too_deep: nesting
# too deep to parse or walk.
FAILURE_CATEGORIES = ("syntax", "newer_syntax", "encoding", "too_deep")


def _resolve(modules: Mapping[str, ModuleInfo], module: str, names: Iterable[str]) -> list[str]:
    found = [candidate for n in names if (candidate := f"{module}.{n}" if module else n) in modules]
    if found:
        return found
    parts = module.split(".") if module else []
    while parts:
        name = ".".join(parts)
        if name in modules:
            return [name]
        parts.pop()
    return []


def _import_edges(modules: Mapping[str, ModuleInfo]) -> list[tuple[str, str, ImportInfo]]:
    edges = []
    for mod in modules.values():
        for imp in mod.imports:
            for t in _resolve(modules, imp.module, imp.names):
                if t != mod.name:
                    edges.append((mod.name, t, imp))
    return edges


@dataclass(frozen=True)
class RepositoryIndex:
    """The shared Repository Index of one scan (FR11.2, FR11.5; SDS Figure 3.13).

    Read-only for the analysers: the records are frozen dataclasses with tuples, the mappings
    are read-only views and the dependency graph is frozen. Syntax trees cannot be frozen
    cheaply, so analysers must treat ``trees`` as read-only too (they never change a node;
    tests/unit/test_repository_index.py checks this for M8, M9, M11 and M12).
    """

    root: Path
    modules: Mapping[str, ModuleInfo]  # by module name
    by_path: Mapping[str, ModuleInfo]
    parse_failures: tuple[ParseFailure, ...]
    graph: nx.DiGraph  # module -> imported repository module (frozen)
    trees: Mapping[str, ast.Module] = field(default_factory=dict, repr=False)  # by path
    sources: Mapping[str, str] = field(default_factory=dict, repr=False)  # by path
    # Paths whose entries were built in this run. The rest were reused from a saved index
    # (FR11.4); a full build lists every parsed path.
    reindexed: tuple[str, ...] = ()
    revision: str | None = None  # commit SHA or "v<N>" the files came from
    exclusions_hash: str | None = None  # of the exclusions used (saved_index.exclusions_hash)

    @property
    def parsed_paths(self) -> list[str]:
        return sorted(self.by_path)

    def get_modules(self) -> list[ModuleInfo]:
        """Every parsed module, in path order."""
        return [self.by_path[p] for p in self.parsed_paths]

    def get_functions(self) -> list[FunctionInfo]:
        """Every function and method of every module, in path order."""
        return [f for m in self.get_modules() for f in m.functions]

    def get_import_graph(self) -> nx.DiGraph:
        """The module dependency graph (frozen)."""
        return self.graph

    def matches(self, revision: str | None, exclusions_hash: str | None) -> bool:
        """True when the index was built from this revision with these exclusions."""
        if self.revision is None or self.exclusions_hash is None:
            return False
        return self.revision == revision and self.exclusions_hash == exclusions_hash

    def import_edges(self) -> list[tuple[str, str, ImportInfo]]:
        """(importer module, imported module, import) for every repository-internal import."""
        return _import_edges(self.modules)

    def resolve(self, module: str, names: Iterable[str]) -> list[str]:
        """Repository modules an import refers to (empty for third-party imports)."""
        return _resolve(self.modules, module, names)


def module_name_for(rel_path: str) -> tuple[str, bool]:
    parts = rel_path[:-3].split("/")  # strip .py
    if len(parts) > 1 and parts[0] == "src":  # src layout: src/pkg/mod.py is pkg.mod
        parts = parts[1:]
    is_package = parts[-1] == "__init__"
    if is_package:
        parts = parts[:-1]
    return ".".join(parts) or "__init__", is_package


def _resolve_relative(current: str, is_package: bool, level: int, module: str | None) -> str:
    base = current.split(".") if current else []
    if not is_package:
        base = base[:-1]
    if level > 1:
        base = base[: len(base) - (level - 1)] if level - 1 <= len(base) else []
    if module:
        base = base + module.split(".")
    return ".".join(base)


class _Collector(ast.NodeVisitor):
    """Gathers one module's records into lists; _collect freezes them."""

    def __init__(self, module_name: str, is_package: bool):
        self.module_name = module_name
        self.is_package = is_package
        self.classes: list[ClassInfo] = []
        self.functions: list[FunctionInfo] = []
        self.imports: list[ImportInfo] = []
        self.symbol_info: list[SymbolInfo] = []
        self.stack: list[tuple[str, str]] = []  # (kind, name)
        self.type_checking = 0
        self.conditional = 0  # depth of module- or class-level if/try bodies
        self.tc_names = {"TYPE_CHECKING"}  # local names for typing.TYPE_CHECKING
        self.typing_names = set(_TYPING_MODULES)  # local names for typing, typing_extensions

    def _qual(self, name: str) -> str:
        return ".".join([n for _, n in self.stack] + [name])

    def _symbol(self, name: str, kind: str, lineno: int) -> None:
        if not self.stack and all(s.name != name for s in self.symbol_info):
            self.symbol_info.append(SymbolInfo(name, kind, lineno))

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        self.classes.append(
            ClassInfo(
                name=node.name,
                qualname=self._qual(node.name),
                lineno=node.lineno,
                end_lineno=node.end_lineno or node.lineno,
                bases=tuple(ast.unparse(b) for b in node.bases),
                has_docstring=ast.get_docstring(node) is not None,
            )
        )
        self._symbol(node.name, "class", node.lineno)
        self.stack.append(("class", node.name))
        self.generic_visit(node)
        self.stack.pop()

    def _function(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        args = [a.arg for a in node.args.posonlyargs + node.args.args + node.args.kwonlyargs]
        self.functions.append(
            FunctionInfo(
                name=node.name,
                qualname=self._qual(node.name),
                lineno=node.lineno,
                end_lineno=node.end_lineno or node.lineno,
                is_method=bool(self.stack) and self.stack[-1][0] == "class",
                is_async=isinstance(node, ast.AsyncFunctionDef),
                args=tuple(args),
                has_docstring=ast.get_docstring(node) is not None,
            )
        )
        self._symbol(node.name, "function", node.lineno)
        self.stack.append(("def", node.name))
        conditional, self.conditional = self.conditional, 0  # a function body runs as a whole
        self.generic_visit(node)
        self.conditional = conditional
        self.stack.pop()

    visit_FunctionDef = _function
    visit_AsyncFunctionDef = _function

    def _kind(self) -> str:
        if self.type_checking:
            return "type_only"
        return "conditional" if self.conditional else "runtime"

    def visit_Import(self, node: ast.Import) -> None:
        kind = self._kind()
        for alias in node.names:
            aliases = ((alias.name, alias.asname),) if alias.asname else ()
            self.imports.append(
                ImportInfo(alias.name, (), node.lineno, 0, aliases=aliases, kind=kind)
            )
            if alias.name in _TYPING_MODULES:  # `import typing as t` makes t.TYPE_CHECKING count
                self.typing_names.add(alias.asname or alias.name)
            if kind != "type_only":  # `import a.b` binds "a"; `import a.b as c` binds "c"
                self._symbol(alias.asname or alias.name.split(".")[0], "import", node.lineno)

    def _is_type_checking(self, test: ast.expr) -> bool:
        if isinstance(test, ast.Name):
            return test.id in self.tc_names
        return (
            isinstance(test, ast.Attribute)
            and test.attr == "TYPE_CHECKING"
            and isinstance(test.value, ast.Name)
            and test.value.id in self.typing_names
        )

    def _branch(self, body: list[ast.stmt]) -> None:
        self.conditional += 1
        for stmt in body:
            self.visit(stmt)
        self.conditional -= 1

    def visit_If(self, node: ast.If) -> None:
        self.visit(node.test)
        if self._is_type_checking(node.test):
            self.type_checking += 1
            self._branch(node.body)
            self.type_checking -= 1
        else:
            self._branch(node.body)
        self._branch(node.orelse)  # the else of `if TYPE_CHECKING:` runs: not type-only

    def visit_Try(self, node: ast.Try | ast.TryStar) -> None:
        self._branch(node.body)
        for handler in node.handlers:
            if handler.type is not None:
                self.visit(handler.type)
            self._branch(handler.body)
        self._branch(node.orelse)
        self._branch(node.finalbody)

    visit_TryStar = visit_Try

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        entries = [a for a in node.names if a.name != "*"]
        if node.level:
            target = _resolve_relative(self.module_name, self.is_package, node.level, node.module)
        else:
            target = node.module or ""
        kind = self._kind()
        self.imports.append(
            ImportInfo(
                target,
                tuple(a.name for a in entries),
                node.lineno,
                node.level,
                aliases=tuple((a.name, a.asname) for a in entries if a.asname),
                kind=kind,
            )
        )
        if not node.level and target in _TYPING_MODULES:
            for a in entries:
                if a.name == "TYPE_CHECKING":  # `from typing import TYPE_CHECKING as TC`
                    self.tc_names.add(a.asname or a.name)
        if kind != "type_only":
            for a in entries:
                self._symbol(a.asname or a.name, "import", node.lineno)

    def _targets(self, target: ast.expr) -> None:
        if isinstance(target, ast.Name):
            kind = "constant" if _CONSTANT.match(target.id) else "variable"
            self._symbol(target.id, kind, target.lineno)
        elif isinstance(target, (ast.Tuple, ast.List)):
            for element in target.elts:
                self._targets(element.value if isinstance(element, ast.Starred) else element)

    def visit_Assign(self, node: ast.Assign) -> None:
        for t in node.targets:
            self._targets(t)
        self.generic_visit(node)

    def visit_AnnAssign(self, node: ast.AnnAssign) -> None:
        if node.value is not None:  # `x: int` alone binds nothing
            self._targets(node.target)
        self.generic_visit(node)


def _syntax_message(exc: SyntaxError) -> str:
    # With feature_version, CPython reports newer syntax as "... only supported in Python
    # 3.N and greater". The message names no repository text, so nothing needs redaction.
    if "only supported in Python" in (exc.msg or ""):
        major, minor = PYTHON_GRAMMAR
        return f"syntax error at line {exc.lineno} (syntax newer than Python {major}.{minor})"
    return f"syntax error at line {exc.lineno}"


def _decode(raw: bytes) -> str:
    """The text of a source file, decoded the way Python does it (PEP 263): an encoding
    declaration, else a UTF-8 byte-order mark, else UTF-8."""
    encoding, _ = tokenize.detect_encoding(io.BytesIO(raw).readline)
    return raw.decode(encoding)


def _decode_reason(exc: Exception) -> str:
    # Fixed texts: the declared encoding name is repository text and is not quoted.
    message = str(exc)
    if isinstance(exc, LookupError) or "unknown encoding" in message:
        return "unknown encoding"
    if "encoding problem" in message:
        return "byte-order mark conflicts with the encoding declaration"
    return "invalid bytes for its encoding"


TOO_DEEP = "is too deeply nested to parse"


def _read_and_parse(root: Path, rel_path: str) -> tuple[bytes, str, ast.Module] | ParseFailure:
    """Read a file as bytes, decode and parse it. It is never imported or run (CON-3)."""
    raw = fs.read_bytes(root / rel_path)
    try:
        source = _decode(raw)
    except (SyntaxError, LookupError, UnicodeDecodeError) as exc:
        # detect_encoding reports encoding problems as SyntaxError; they are not syntax errors.
        return ParseFailure(
            rel_path, f"cannot be decoded ({_decode_reason(exc)})", None, "encoding"
        )
    try:
        tree = ast.parse(
            source, filename=rel_path, type_comments=False, feature_version=PYTHON_GRAMMAR
        )
    except SyntaxError as exc:
        return ParseFailure(rel_path, _syntax_message(exc), exc.lineno, _syntax_category(source))
    except (RecursionError, MemoryError):  # MemoryError: "Parser stack overflowed"
        return ParseFailure(rel_path, TOO_DEEP, None, "too_deep")
    return raw, source, tree


def _syntax_category(source: str) -> str:
    """newer_syntax when the interpreter's own grammar accepts what Python 3.12 rejects.
    On a 3.12 interpreter both parses fail, so newer syntax is reported as syntax there."""
    try:
        ast.parse(source, type_comments=False)  # parsed only, never compiled or run (CON-3)
    except Exception:  # any failure (SyntaxError, RecursionError, MemoryError) means syntax
        return "syntax"
    return "newer_syntax"


def _collect(rel_path: str, raw: bytes, source: str, tree: ast.Module) -> ModuleInfo | ParseFailure:
    name, is_package = module_name_for(rel_path)
    collector = _Collector(name, is_package)
    try:
        collector.visit(tree)
    except RecursionError:  # parses, but too deep for the recursive tree walk
        return ParseFailure(rel_path, TOO_DEEP, None, "too_deep")
    return ModuleInfo(
        name=name,
        path=rel_path,
        is_package=is_package,
        line_count=len(source.splitlines()),
        sha1=hashlib.sha1(raw).hexdigest(),
        has_docstring=ast.get_docstring(tree) is not None,
        classes=tuple(collector.classes),
        functions=tuple(collector.functions),
        imports=tuple(collector.imports),
        symbols=tuple(s.name for s in collector.symbol_info),
        symbol_info=tuple(collector.symbol_info),
    )


def parse_file(root: Path, rel_path: str) -> tuple[ModuleInfo, ast.Module, str] | ParseFailure:
    parsed = _read_and_parse(root, rel_path)
    if isinstance(parsed, ParseFailure):
        return parsed
    raw, source, tree = parsed
    module = _collect(rel_path, raw, source, tree)
    if isinstance(module, ParseFailure):
        return module
    return module, tree, source


def build_graph(modules: Mapping[str, ModuleInfo]) -> nx.DiGraph:
    """The frozen module dependency graph. Shared by build_index and the saved-index loader,
    so a loaded index has exactly the graph a fresh build would give."""
    graph = nx.DiGraph()
    graph.add_nodes_from(modules)
    # One edge per module pair holding every import between them; nothing is overwritten.
    pairs: dict[tuple[str, str], list[ImportInfo]] = {}
    for src, dst, imp in _import_edges(modules):
        pairs.setdefault((src, dst), []).append(imp)
    for (src, dst), imports in pairs.items():
        imports.sort(key=lambda i: i.lineno)
        graph.add_edge(
            src,
            dst,
            imports=tuple(imports),
            lineno=imports[0].lineno,
            type_only=all(i.type_only for i in imports),
        )
    return nx.freeze(graph)


def build_index(
    root: Path,
    rel_paths: list[str],
    saved: Mapping[str, ModuleInfo] | None = None,
    changed: set[str] | None = None,
    revision: str | None = None,
    exclusions_hash: str | None = None,
    check: Callable[[], None] | None = None,
) -> RepositoryIndex:
    """Index the files. Every file is read and parsed, so analysers get every syntax tree.

    ``check``, when given, is called before each file is parsed. M5 does not know what it
    checks and lets whatever it raises pass up (M7 passes its scan deadline). The index is
    only built at the end, so a stopped build leaves no partial index behind.

    With ``saved`` (entries of a saved index, by path) and ``changed`` (the paths of a
    diff-aware scan's change set), an entry is reused when its file is not in the change set
    and its content hash still matches; only the other files are indexed again (FR11.4).
    Entries of deleted files, and the old path of a renamed file, are not carried over.
    """
    saved = saved or {}
    changed = changed or set()
    modules: dict[str, ModuleInfo] = {}
    by_path: dict[str, ModuleInfo] = {}
    failures: list[ParseFailure] = []
    trees: dict[str, ast.Module] = {}
    sources: dict[str, str] = {}
    reindexed: list[str] = []
    for rel in sorted(rel_paths):
        if check is not None:
            check()
        parsed = _read_and_parse(root, rel)
        if isinstance(parsed, ParseFailure):
            failures.append(parsed)
            continue
        raw, source, tree = parsed
        module = saved.get(rel)
        # The hash check also covers changes the change set doesn't list (a three-dot
        # compare starts at the merge base, not at the revision the index was saved from).
        if module is None or rel in changed or module.sha1 != hashlib.sha1(raw).hexdigest():
            module = _collect(rel, raw, source, tree)
            if isinstance(module, ParseFailure):
                failures.append(module)
                continue
            reindexed.append(rel)
        # Two files can map to one module name (e.g. a.py and a/__init__.py); keep the first.
        modules.setdefault(module.name, module)
        by_path[rel] = module
        trees[rel] = tree
        sources[rel] = source
    return RepositoryIndex(
        root=root,
        modules=MappingProxyType(modules),
        by_path=MappingProxyType(by_path),
        parse_failures=tuple(failures),
        graph=build_graph(modules),
        trees=MappingProxyType(trees),
        sources=MappingProxyType(sources),
        reindexed=tuple(reindexed),
        revision=revision,
        exclusions_hash=exclusions_hash,
    )
