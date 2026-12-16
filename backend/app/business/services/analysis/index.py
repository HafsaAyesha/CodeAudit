"""Repository Parser and Indexer (Module 5, FR11).

Parses Python files with the standard-library ast module (never importing or executing them)
and records modules, classes, functions, methods, imports and source locations, plus the
module dependency graph between repository modules.

Files are parsed with the Python 3.12 grammar (OE-10). Syntax from a newer Python version is a
parse failure (SRS Table 2.22), even when the worker runs a newer interpreter.
"""

import ast
import hashlib
from dataclasses import dataclass, field
from pathlib import Path

import networkx as nx

from app.persistence.filesystem import workspace as fs

PYTHON_GRAMMAR = (3, 12)  # OE-10: the Python 3.12 parser


@dataclass
class FunctionInfo:
    name: str
    qualname: str
    lineno: int
    end_lineno: int
    is_method: bool
    is_async: bool
    args: list[str]
    has_docstring: bool


@dataclass
class ClassInfo:
    name: str
    qualname: str
    lineno: int
    end_lineno: int
    bases: list[str]
    has_docstring: bool


@dataclass
class ImportInfo:
    module: str  # absolute dotted name as written or resolved from a relative import
    names: list[str]
    lineno: int
    level: int
    type_only: bool = False  # inside `if TYPE_CHECKING:`; never runs, so not a real dependency


@dataclass
class ModuleInfo:
    name: str
    path: str  # repository-relative POSIX path
    is_package: bool
    line_count: int
    sha1: str
    has_docstring: bool
    classes: list[ClassInfo] = field(default_factory=list)
    functions: list[FunctionInfo] = field(default_factory=list)
    imports: list[ImportInfo] = field(default_factory=list)
    symbols: list[str] = field(default_factory=list)  # top-level names defined


@dataclass
class ParseFailure:
    path: str
    message: str
    line: int | None


@dataclass
class RepositoryIndex:
    root: Path
    modules: dict[str, ModuleInfo]  # by module name
    by_path: dict[str, ModuleInfo]
    parse_failures: list[ParseFailure]
    graph: nx.DiGraph  # module -> imported repository module
    trees: dict[str, ast.Module] = field(default_factory=dict, repr=False)  # by path
    sources: dict[str, str] = field(default_factory=dict, repr=False)  # by path
    # Paths whose entries were built in this run. The rest were reused from a saved index
    # (FR11.4); a full build lists every parsed path.
    reindexed: list[str] = field(default_factory=list)

    @property
    def parsed_paths(self) -> list[str]:
        return sorted(self.by_path)

    def import_edges(self) -> list[tuple[str, str, ImportInfo]]:
        """(importer module, imported module, import) for every repository-internal import."""
        edges = []
        for mod in self.modules.values():
            for imp in mod.imports:
                target = self.resolve(imp.module, imp.names)
                for t in target:
                    if t != mod.name:
                        edges.append((mod.name, t, imp))
        return edges

    def resolve(self, module: str, names: list[str]) -> list[str]:
        """Repository modules an import refers to (empty for third-party imports)."""
        found: list[str] = []
        for n in names:
            candidate = f"{module}.{n}" if module else n
            if candidate in self.modules:
                found.append(candidate)
        if found:
            return found
        parts = module.split(".") if module else []
        while parts:
            name = ".".join(parts)
            if name in self.modules:
                return [name]
            parts.pop()
        return []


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
    def __init__(self, module: ModuleInfo):
        self.module = module
        self.stack: list[tuple[str, str]] = []  # (kind, name)
        self.type_checking = 0

    def _qual(self, name: str) -> str:
        return ".".join([n for _, n in self.stack] + [name])

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        self.module.classes.append(
            ClassInfo(
                name=node.name,
                qualname=self._qual(node.name),
                lineno=node.lineno,
                end_lineno=node.end_lineno or node.lineno,
                bases=[ast.unparse(b) for b in node.bases],
                has_docstring=ast.get_docstring(node) is not None,
            )
        )
        if not self.stack:
            self.module.symbols.append(node.name)
        self.stack.append(("class", node.name))
        self.generic_visit(node)
        self.stack.pop()

    def _function(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        args = [a.arg for a in node.args.posonlyargs + node.args.args + node.args.kwonlyargs]
        self.module.functions.append(
            FunctionInfo(
                name=node.name,
                qualname=self._qual(node.name),
                lineno=node.lineno,
                end_lineno=node.end_lineno or node.lineno,
                is_method=bool(self.stack) and self.stack[-1][0] == "class",
                is_async=isinstance(node, ast.AsyncFunctionDef),
                args=args,
                has_docstring=ast.get_docstring(node) is not None,
            )
        )
        if not self.stack:
            self.module.symbols.append(node.name)
        self.stack.append(("def", node.name))
        self.generic_visit(node)
        self.stack.pop()

    visit_FunctionDef = _function
    visit_AsyncFunctionDef = _function

    def visit_Import(self, node: ast.Import) -> None:
        for alias in node.names:
            self.module.imports.append(
                ImportInfo(alias.name, [], node.lineno, 0, self.type_checking > 0)
            )

    def visit_If(self, node: ast.If) -> None:
        test = node.test
        name = test.id if isinstance(test, ast.Name) else getattr(test, "attr", "")
        if name == "TYPE_CHECKING":
            self.type_checking += 1
            for stmt in node.body:
                self.visit(stmt)
            self.type_checking -= 1
            for stmt in node.orelse:
                self.visit(stmt)
            return
        self.generic_visit(node)

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        names = [a.name for a in node.names if a.name != "*"]
        if node.level:
            target = _resolve_relative(
                self.module.name, self.module.is_package, node.level, node.module
            )
        else:
            target = node.module or ""
        self.module.imports.append(
            ImportInfo(target, names, node.lineno, node.level, self.type_checking > 0)
        )

    def visit_Assign(self, node: ast.Assign) -> None:
        if not self.stack:
            for t in node.targets:
                if isinstance(t, ast.Name):
                    self.module.symbols.append(t.id)
        self.generic_visit(node)


def _syntax_message(exc: SyntaxError) -> str:
    # With feature_version, CPython reports newer syntax as "... only supported in Python
    # 3.N and greater". The message names no repository text, so nothing needs redaction.
    if "only supported in Python" in (exc.msg or ""):
        major, minor = PYTHON_GRAMMAR
        return f"uses syntax newer than Python {major}.{minor} at line {exc.lineno}"
    return f"syntax error at line {exc.lineno}"


def _read_and_parse(root: Path, rel_path: str) -> tuple[bytes, str, ast.Module] | ParseFailure:
    try:
        raw = fs.read_bytes(root / rel_path)
        source = raw.decode("utf-8-sig")
        tree = ast.parse(
            source, filename=rel_path, type_comments=False, feature_version=PYTHON_GRAMMAR
        )
    except SyntaxError as exc:
        return ParseFailure(rel_path, _syntax_message(exc), exc.lineno)
    except (UnicodeDecodeError, ValueError) as exc:
        return ParseFailure(rel_path, f"cannot be decoded ({type(exc).__name__})", None)
    except RecursionError:
        return ParseFailure(rel_path, "is too deeply nested to parse", None)
    return raw, source, tree


def _collect(rel_path: str, raw: bytes, source: str, tree: ast.Module) -> ModuleInfo:
    name, is_package = module_name_for(rel_path)
    module = ModuleInfo(
        name=name,
        path=rel_path,
        is_package=is_package,
        line_count=len(source.splitlines()),
        sha1=hashlib.sha1(raw).hexdigest(),
        has_docstring=ast.get_docstring(tree) is not None,
    )
    _Collector(module).visit(tree)
    return module


def parse_file(root: Path, rel_path: str) -> tuple[ModuleInfo, ast.Module, str] | ParseFailure:
    parsed = _read_and_parse(root, rel_path)
    if isinstance(parsed, ParseFailure):
        return parsed
    raw, source, tree = parsed
    return _collect(rel_path, raw, source, tree), tree, source


def build_index(
    root: Path,
    rel_paths: list[str],
    saved: dict[str, ModuleInfo] | None = None,
    changed: set[str] | None = None,
) -> RepositoryIndex:
    """Index the files. Every file is read and parsed, so analysers get every syntax tree.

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
            reindexed.append(rel)
        # Two files can map to one module name (e.g. a.py and a/__init__.py); keep the first.
        modules.setdefault(module.name, module)
        by_path[rel] = module
        trees[rel] = tree
        sources[rel] = source
    index = RepositoryIndex(
        root, modules, by_path, failures, nx.DiGraph(), trees, sources, reindexed
    )
    index.graph.add_nodes_from(modules)
    for src, dst, imp in index.import_edges():
        if imp.type_only:
            continue
        if not index.graph.has_edge(src, dst):
            index.graph.add_edge(src, dst, lineno=imp.lineno)
    return index
