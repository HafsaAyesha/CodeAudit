"""Module 5 Phase 1: the Repository Index data model (FE-2, FR11.2; SDS Figure 3.13).

The records name modules, packages, classes, methods, functions, symbols, imports (with their
aliases), source locations, parse failures and the dependency graph. The finished index is
read-only for the analysers, and running every analyser leaves every syntax tree unchanged.
"""

import ast
import json
import sys
from dataclasses import FrozenInstanceError
from pathlib import Path

import networkx as nx
import pytest

from app.business.rules.registry import get_analyser
from app.business.services.analysis import saved_index
from app.business.services.analysis.analysers import ml as ml_analyser
from app.business.services.analysis.index import (
    FAILURE_CATEGORIES,
    SYMBOL_KINDS,
    ImportInfo,
    ParseFailure,
    build_index,
    parse_file,
)
from app.business.services.analysis.ml_model import parse_manifest
from app.core.config import get_settings
from tests.business_rules.repository_parser.test_index_grammar import NEWER, PYTHON_312
from tests.outside_scope.integration.test_ml import FakePredictor, manifest_data
from tests.outside_scope.integration.test_ml import model_dir as model_dir  # noqa: F401  (fixture)
from tests.support.analysers import LAYERS, context
from tests.support.analysers import sample as sample  # noqa: F401  (fixture)

FILES = {
    "shop/__init__.py": '"""Shop package."""\n',
    "shop/models.py": (
        "import json as js\n"  # 1
        "import os.path\n"  # 2
        "from typing import TYPE_CHECKING\n"  # 3
        "from .util import slug, clean as tidy\n"  # 4
        "if TYPE_CHECKING:\n"  # 5
        "    from decimal import Decimal\n"  # 6
        "RATE = 0.2\n"  # 7
        "first, *rest = (1, 2, 3)\n"  # 8
        "count: int = 0\n"  # 9
        "label: str\n"  # 10
        "\n"  # 11
        "\n"  # 12
        "class Item(Base):\n"  # 13
        '    """An item."""\n'  # 14
        "\n"  # 15
        "    size = 1\n"  # 16
        "\n"  # 17
        "    def price(self, qty, *, vat=True):\n"  # 18
        "        local = 1\n"  # 19
        "        return local\n"  # 20
        "\n"  # 21
        "    async def save(self):\n"  # 22
        "        def inner():\n"  # 23
        "            return 2\n"  # 24
        "        return inner()\n"  # 25
        "\n"  # 26
        "\n"  # 27
        "def total(items):\n"  # 28
        "    return sum(items)\n"  # 29
    ),
    "shop/util.py": "def slug(s):\n    return s\n\n\ndef clean(s):\n    return s\n",
    "shop/broken.py": "def oops(:\n",
}


@pytest.fixture
def index(tmp_path: Path):
    for rel, text in FILES.items():
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text(text)
    return build_index(tmp_path, sorted(FILES), revision="a" * 40, exclusions_hash="h1")


# ------------------------------------------------------------------ records (FR11.2)


def test_modules_and_packages(index):
    assert [m.name for m in index.get_modules()] == ["shop", "shop.models", "shop.util"]
    package = index.modules["shop"]
    assert package.path == "shop/__init__.py" and package.is_package and package.has_docstring
    models = index.by_path["shop/models.py"]
    assert models.name == "shop.models" and not models.is_package
    assert models.line_count == 29


def test_classes_methods_and_functions(index):
    """ATC-11."""
    models = index.modules["shop.models"]
    [item] = models.classes
    assert (item.name, item.qualname, item.lineno, item.end_lineno) == ("Item", "Item", 13, 25)
    assert item.bases == ("Base",) and item.has_docstring
    functions = {f.qualname: f for f in models.functions}
    assert list(functions) == ["Item.price", "Item.save", "Item.save.inner", "total"]
    price = functions["Item.price"]
    assert (price.name, price.lineno, price.end_lineno) == ("price", 18, 20)
    assert price.is_method and not price.is_async
    assert price.args == ("self", "qty", "vat")
    save = functions["Item.save"]
    assert save.is_method and save.is_async and (save.lineno, save.end_lineno) == (22, 25)
    inner = functions["Item.save.inner"]
    assert not inner.is_method and (inner.lineno, inner.end_lineno) == (23, 24)
    total = functions["total"]
    assert not total.is_method and (total.lineno, total.end_lineno) == (28, 29)
    # Every method lies inside its class.
    for f in models.functions:
        if f.qualname.startswith("Item."):
            assert item.lineno <= f.lineno <= f.end_lineno <= item.end_lineno


def test_symbols_are_module_level_names(index):
    symbols = index.modules["shop.models"].symbols
    # Variables and constants, classes, functions, imported names by their alias.
    assert set(symbols) == {
        "js",
        "os",
        "TYPE_CHECKING",
        "slug",
        "tidy",
        "RATE",
        "first",
        "rest",
        "count",
        "Item",
        "total",
    }
    # Not symbols: type-only imports, annotations without a value, class and local names.
    assert not {"Decimal", "label", "size", "local", "price", "inner"} & set(symbols)


def test_imports_keep_their_aliases_and_locations(index):
    imports = index.modules["shop.models"].imports
    assert imports[0] == ImportInfo("json", (), 1, 0, False, (("json", "js"),))
    assert imports[1] == ImportInfo("os.path", (), 2, 0, False, ())
    assert imports[3] == ImportInfo(
        "shop.util", ("slug", "clean"), 4, 1, False, (("clean", "tidy"),)
    )
    assert imports[4] == ImportInfo("decimal", ("Decimal",), 6, 0, True, ())


def test_parse_failures_and_graph(index):
    assert [(f.path, f.line) for f in index.parse_failures] == [("shop/broken.py", 1)]
    assert "shop/broken.py" not in index.by_path
    graph = index.get_import_graph()
    assert set(graph.nodes) == {"shop", "shop.models", "shop.util"}
    assert list(graph.edges) == [("shop.models", "shop.util")]
    edge = graph.edges["shop.models", "shop.util"]
    assert (edge["lineno"], edge["type_only"]) == (4, False)
    assert [i.lineno for i in edge["imports"]] == [4]


def test_get_functions_covers_every_module(index):
    names = [(f.qualname) for f in index.get_functions()]
    assert names == ["Item.price", "Item.save", "Item.save.inner", "total", "slug", "clean"]


def test_matches(index, tmp_path: Path):
    assert index.revision == "a" * 40 and index.exclusions_hash == "h1"
    assert index.matches("a" * 40, "h1")
    assert not index.matches("b" * 40, "h1")
    assert not index.matches("a" * 40, "h2")
    bare = build_index(tmp_path, ["shop/util.py"])
    assert bare.revision is None and bare.exclusions_hash is None
    assert not bare.matches(None, None)
    assert not bare.matches("a" * 40, "h1")


# ------------------------------------------------------------------ read-only


def test_records_are_frozen(index):
    module = index.modules["shop.models"]
    with pytest.raises(FrozenInstanceError):
        module.name = "x"
    with pytest.raises(FrozenInstanceError):
        module.classes[0].name = "x"
    with pytest.raises(FrozenInstanceError):
        module.functions[0].lineno = 1
    with pytest.raises(FrozenInstanceError):
        module.imports[0].module = "x"
    with pytest.raises(FrozenInstanceError):
        index.parse_failures[0].message = "x"
    with pytest.raises(FrozenInstanceError):
        index.revision = "x"
    with pytest.raises(AttributeError):
        module.symbols.append("x")  # a tuple
    with pytest.raises(AttributeError):
        index.parse_failures.append(None)


def test_mappings_are_read_only(index):
    for mapping in (index.modules, index.by_path, index.trees, index.sources):
        with pytest.raises(TypeError):
            mapping["x"] = None
        with pytest.raises(TypeError):
            del mapping[next(iter(mapping))]


def test_graph_is_frozen(index):
    graph = index.get_import_graph()
    assert nx.is_frozen(graph)
    with pytest.raises(nx.NetworkXError):
        graph.add_edge("shop.util", "shop.models")
    with pytest.raises(nx.NetworkXError):
        graph.remove_node("shop")


def _dumps(index) -> dict[str, str]:
    return {path: ast.dump(tree, include_attributes=True) for path, tree in index.trees.items()}


@pytest.mark.parametrize("analyser", ["STATIC", "ARCHITECTURE", "SE_STANDARDS"])
def test_analysers_leave_the_trees_unchanged(sample, analyser):  # noqa: F811
    ctx = context(sample, architecture=LAYERS)
    before = _dumps(ctx.index)
    get_analyser(analyser).run(ctx)
    assert _dumps(ctx.index) == before


def test_ml_leaves_the_trees_unchanged(sample, model_dir, monkeypatch):  # noqa: F811
    predictor = FakePredictor(parse_manifest(manifest_data()))
    monkeypatch.setattr(ml_analyser, "get_predictor", lambda: predictor)
    ctx = context(sample)
    before = _dumps(ctx.index)
    get_analyser("ML").run(ctx)
    assert predictor.seen  # the classifier did look at the functions
    assert _dumps(ctx.index) == before


# ------------------------------------------------------------------ discovery (Phase 2)


def test_build_index_has_no_limits(tmp_path: Path, monkeypatch):
    """M5 indexes every file M7 gives it; the 500-file and 50 MB limits are M7's (FR12.3)."""
    monkeypatch.setattr(get_settings(), "upload_max_python_files", 2)
    monkeypatch.setattr(get_settings(), "upload_max_bytes", 10)
    paths = [f"pkg/m{i:03}.py" for i in range(501)]
    (tmp_path / "pkg").mkdir()
    for rel in paths:
        (tmp_path / rel).write_text("X = 1\n")
    index = build_index(tmp_path, paths)
    assert len(index.by_path) == 501 and index.parse_failures == ()


def test_build_index_reads_only_the_files_it_is_given(tmp_path: Path):
    """No walking or exclusion logic in M5: a file not in the list is never parsed."""
    (tmp_path / "a.py").write_text("X = 1\n")
    (tmp_path / "excluded.py").write_text("def broken(:\n")
    index = build_index(tmp_path, ["a.py"])
    assert list(index.by_path) == ["a.py"] and index.parse_failures == ()


# ------------------------------------------------------------------ safe parsing (Phase 3)
# FE-1, FR11.1, FR11.3, CON-3, SEC-7 and SRS Table 2.22. Runs on Python 3.12 (CI) and 3.13+.


def _parse(tmp_path: Path, name: str, raw: bytes):
    (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
    (tmp_path / name).write_bytes(raw)
    return parse_file(tmp_path, name)


@pytest.mark.parametrize("name", sorted(PYTHON_312))
def test_python_312_syntax_parses(tmp_path: Path, name: str):
    result = _parse(tmp_path, name, PYTHON_312[name].encode())
    assert isinstance(result, tuple), result


@pytest.mark.parametrize("name", sorted(NEWER))
def test_newer_syntax_is_a_parse_failure(tmp_path: Path, name: str):
    result = _parse(tmp_path, name, NEWER[name].encode())
    assert isinstance(result, ParseFailure)
    assert result.message.startswith("syntax error at line ")


def test_encoding_declaration_is_used(tmp_path: Path):
    raw = "# -*- coding: latin-1 -*-\nNAME = 'café'\n".encode("latin-1")
    result = _parse(tmp_path, "latin.py", raw)
    assert isinstance(result, tuple), result
    _, _, source = result
    assert "café" in source


def test_utf8_bom_is_accepted(tmp_path: Path):
    result = _parse(tmp_path, "bom.py", b"\xef\xbb\xbfX = 1\n")
    assert isinstance(result, tuple), result
    assert result[2] == "X = 1\n"  # the mark is not part of the source


def test_no_declaration_defaults_to_utf8(tmp_path: Path):
    result = _parse(tmp_path, "utf8.py", "GREETING = 'مرحبا'\n".encode())
    assert isinstance(result, tuple), result
    assert "مرحبا" in result[2]


@pytest.mark.parametrize(
    ("raw", "reason"),
    [
        (b"# coding: nope\nX = 1\n", "unknown encoding"),
        (b"\xef\xbb\xbf# coding: latin-1\nX = 1\n", "byte-order mark conflicts"),
        (b"X = '\xff\xfe'\n", "invalid bytes"),
        (b"# coding: utf-8\nX = '\xff'\n", "invalid bytes"),
    ],
)
def test_bad_encoding_is_a_parse_failure(tmp_path: Path, raw: bytes, reason: str):
    """ATC-12."""
    result = _parse(tmp_path, "enc.py", raw)
    assert isinstance(result, ParseFailure)
    assert result.message.startswith("cannot be decoded (") and reason in result.message
    assert "syntax error" not in result.message
    assert "nope" not in result.message  # repository text is not quoted


@pytest.mark.parametrize(
    "source",
    [
        "X = " + "-" * 200_000 + "1\n",  # parser stack overflow (MemoryError)
        "X = " + "not " * 100_000 + "y\n",
        "X = " + " + ".join(["a"] * 1000) + "\n",  # parses; the collector recurses too deep
    ],
    ids=["unary", "not", "plus-chain"],
)
def test_too_deep_source_is_a_parse_failure(tmp_path: Path, source: str):
    result = _parse(tmp_path, "deep.py", source.encode())
    assert isinstance(result, ParseFailure)
    assert result.message == "is too deeply nested to parse"


def test_parsing_never_runs_repository_code(tmp_path: Path):
    """ATC-13."""
    marker = tmp_path / "MARKER"
    hostile = (
        "import pathlib, sys\n"
        f"pathlib.Path({str(marker)!r}).write_text('ran')\n"
        "raise SystemExit(3)\n"
    )
    files = {
        "evil.py": hostile,
        "conftest.py": hostile,
        "setup.py": hostile,
        "sitecustomize.py": hostile,
        "pkg/__init__.py": hostile,
    }
    for rel, text in files.items():
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text(text)
    index = build_index(tmp_path, sorted(files))
    assert sorted(index.by_path) == sorted(files)
    assert not marker.exists()


def test_one_bad_file_does_not_stop_the_others(tmp_path: Path):
    """ATC-14."""
    files = {
        "good.py": b"X = 1\n",
        "syntax.py": b"def broken(:\n",
        "encoding.py": b"# coding: nope\nX = 1\n",
        "deep.py": ("X = " + "-" * 200_000 + "1\n").encode(),
    }
    for rel, raw in files.items():
        (tmp_path / rel).write_bytes(raw)
    index = build_index(tmp_path, sorted(files))
    assert list(index.by_path) == ["good.py"]
    reasons = {f.path: f.message for f in index.parse_failures}
    assert reasons == {
        "syntax.py": "syntax error at line 1",
        "encoding.py": "cannot be decoded (unknown encoding)",
        "deep.py": "is too deeply nested to parse",
    }


# ------------------------------------------------------------------ symbols and locations (Phase 4)
# FE-2, FR11.2, SDS Figure 3.13.

SAMPLE_SOURCE = (
    "import os.path as osp, json\n"  # 1
    "from typing import Any as A\n"  # 2
    "MAX: int = 3\n"  # 3
    "a, b = 1, 2\n"  # 4
    'VERSION = "1"\n'  # 5
    "@dec\n"  # 6
    "def f():\n"  # 7
    "    def g(): pass\n"  # 8
    "class C:\n"  # 9
    "    X = 1\n"  # 10
    "    class D:\n"  # 11
    "        def m(self): pass\n"  # 12
)


def _module(tmp_path: Path, source: str, name: str = "sample.py"):
    result = _parse(tmp_path, name, source.encode())
    assert isinstance(result, tuple), result
    return result[0]


@pytest.mark.parametrize(
    ("path", "name", "package"),
    [
        ("main.py", "main", False),
        ("app/services/billing.py", "app.services.billing", False),
        ("app/services/__init__.py", "app.services", True),
        ("src/pkg/mod.py", "pkg.mod", False),  # src layout
        ("ns/mod.py", "ns.mod", False),  # namespace package (no __init__.py)
        ("src.py", "src", False),
        ("__init__.py", "__init__", True),  # root __init__.py: edge case, kept
    ],
)
def test_module_names(tmp_path: Path, path: str, name: str, package: bool):
    module = _module(tmp_path, "X = 1\n", path)
    assert (module.name, module.is_package) == (name, package)


def test_namespace_package_modules_resolve(tmp_path: Path):
    files = {"ns/mod.py": "X = 1\n", "app.py": "from ns import mod\n"}
    for rel, text in files.items():
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text(text)
    index = build_index(tmp_path, sorted(files))
    assert "ns.mod" in index.modules and "ns" not in index.modules  # no fake entry
    [imp] = index.modules["app"].imports
    assert index.resolve(imp.module, imp.names) == ["ns.mod"]
    assert ("app", "ns.mod") in index.get_import_graph().edges


def test_nested_qualified_names(tmp_path: Path):
    source = SAMPLE_SOURCE + "class E:\n    async def run(self): pass\n"
    functions = {f.qualname: f for f in _module(tmp_path, source).functions}
    assert functions["C.D.m"].is_method
    assert not functions["f.g"].is_method  # nested in a function, not a class
    assert functions["E.run"].is_method and functions["E.run"].is_async
    assert not functions["f"].is_async


def test_start_and_end_lines(tmp_path: Path):
    source = SAMPLE_SOURCE + "def h(\n    x,\n    y,\n):\n    return x\n"  # 13 to 17
    module = _module(tmp_path, source)
    lines = {i.qualname: (i.lineno, i.end_lineno) for i in (*module.functions, *module.classes)}
    assert lines["f"] == (7, 8)  # decorated: starts on its def line, not on @dec (6)
    assert lines["f.g"] == (8, 8)
    assert lines["C"] == (9, 12)
    assert lines["C.D"] == (11, 12)
    assert lines["C.D.m"] == (12, 12)
    assert lines["h"] == (13, 17)  # multi-line signature


def test_symbols_and_kinds(tmp_path: Path):
    module = _module(tmp_path, SAMPLE_SOURCE)
    assert [(s.name, s.kind, s.lineno) for s in module.symbol_info] == [
        ("osp", "import", 1),
        ("json", "import", 1),
        ("A", "import", 2),
        ("MAX", "constant", 3),
        ("a", "variable", 4),
        ("b", "variable", 4),
        ("VERSION", "constant", 5),
        ("f", "function", 7),
        ("C", "class", 9),
    ]
    assert module.symbols == ("osp", "json", "A", "MAX", "a", "b", "VERSION", "f", "C")
    assert {s.kind for s in module.symbol_info} <= set(SYMBOL_KINDS)


def test_names_inside_functions_and_classes_are_not_symbols(tmp_path: Path):
    source = SAMPLE_SOURCE + "def k():\n    local = 1\n    LIMIT = 2\n    return local\n"
    symbols = _module(tmp_path, source).symbols
    assert not {"X", "D", "m", "g", "local", "LIMIT"} & set(symbols)


def test_import_aliases_recorded(tmp_path: Path):
    source = "import x.y as z\nfrom m import a as b, c\nimport plain\n"
    imports = _module(tmp_path, source).imports
    assert [(i.module, i.names, i.aliases) for i in imports] == [
        ("x.y", (), (("x.y", "z"),)),
        ("m", ("a", "c"), (("a", "b"),)),
        ("plain", (), ()),
    ]


def test_findings_use_index_locations(tmp_path: Path):
    (tmp_path / "sample.py").write_text(SAMPLE_SOURCE)
    ctx = context(tmp_path, architecture={})
    assert ctx.enclosing_symbol("sample.py", 12) == "C.D.m"
    assert ctx.enclosing_symbol("sample.py", 8) == "f.g"
    assert ctx.enclosing_symbol("sample.py", 10) == "C"
    assert ctx.enclosing_symbol("sample.py", 3) == ""  # module level


# M5 Phase 5A: import kinds and aliased TYPE_CHECKING. The graph itself is Phase 5B.


def _index(tmp_path: Path, files: dict[str, str]):
    for rel, text in files.items():
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text(text)
    return build_index(tmp_path, sorted(files))


PKG = {"pkg/__init__.py": "", "pkg/a.py": "def f(): pass\n"}


@pytest.mark.parametrize(
    ("source", "module", "names"),
    [
        ("import pkg.a\n", "pkg.a", ()),
        ("from pkg import a\n", "pkg", ("a",)),
        ("from pkg.a import f\n", "pkg.a", ("f",)),
    ],
)
def test_absolute_imports(tmp_path: Path, source: str, module: str, names: tuple):
    index = _index(tmp_path, {**PKG, "main.py": source})
    [imp] = index.modules["main"].imports
    assert imp == ImportInfo(module, names, 1, 0)
    assert index.resolve(imp.module, imp.names) == ["pkg.a"]
    assert ("main", "pkg.a") in index.graph.edges


@pytest.mark.parametrize(
    ("path", "source", "module", "level", "target"),
    [
        ("app/svc/c.py", "from . import b\n", "app.svc", 1, "app.svc.b"),
        ("app/svc/c.py", "from .b import f\n", "app.svc.b", 1, "app.svc.b"),
        ("app/svc/c.py", "from ..core import x\n", "app.core", 2, "app.core"),
        ("app/svc/__init__.py", "from . import b\n", "app.svc", 1, "app.svc.b"),
        ("app/svc/__init__.py", "from ..core import x\n", "app.core", 2, "app.core"),
    ],
)
def test_relative_imports(
    tmp_path: Path, path: str, source: str, module: str, level: int, target: str
):
    files = {
        "app/__init__.py": "",
        "app/core.py": "x = 1\n",
        "app/svc/b.py": "def f(): pass\n",
        "app/svc/__init__.py": "",
    }
    index = _index(tmp_path, {**files, path: source})
    [imp] = index.by_path[path].imports
    assert (imp.module, imp.level, imp.kind) == (module, level, "runtime")
    assert index.resolve(imp.module, imp.names) == [target]
    assert (index.by_path[path].name, target) in index.graph.edges


@pytest.mark.parametrize(
    ("source", "kinds"),
    [
        ("import os\n", ["runtime"]),
        ("import sys\nif sys.version_info >= (3, 11):\n    import tomllib\n"
         "else:\n    import tomli\n",
         ["runtime", "conditional", "conditional"]),
        ("try:\n    import ujson\nexcept ImportError:\n    import json\n",
         ["conditional", "conditional"]),
        ("class C:\n    if True:\n        import os\n", ["conditional"]),
        ("from typing import TYPE_CHECKING\nif TYPE_CHECKING:\n    import decimal\n",
         ["runtime", "type_only"]),
        ("if True:\n    if TYPE_CHECKING:\n        import decimal\n", ["type_only"]),
        ("def f():\n    import os\n", ["runtime"]),
        ("if True:\n    def f():\n        import os\n", ["runtime"]),
    ],
)  # fmt: skip
def test_import_kinds(tmp_path: Path, source: str, kinds: list[str]):
    imports = _module(tmp_path, source).imports
    assert [i.kind for i in imports] == kinds
    assert [i.type_only for i in imports] == [k == "type_only" for k in kinds]


@pytest.mark.parametrize(
    "header",
    [
        "from typing import TYPE_CHECKING as TC\nif TC:\n",
        "import typing as t\nif t.TYPE_CHECKING:\n",
        "import typing_extensions as te\nif te.TYPE_CHECKING:\n",
        "import typing\nif typing.TYPE_CHECKING:\n",
    ],
)
def test_aliased_type_checking(tmp_path: Path, header: str):
    source = header + "    from app.services import billing\nelse:\n    import json\n"
    *_, guarded, other = _module(tmp_path, source).imports
    assert (guarded.module, guarded.kind, guarded.type_only) == ("app.services", "type_only", True)
    assert (other.module, other.kind, other.type_only) == ("json", "conditional", False)


def test_other_names_are_not_type_checking(tmp_path: Path):
    source = "import config\nif config.TYPE_CHECKING:\n    import json\nif TC:\n    import os\n"
    assert [i.kind for i in _module(tmp_path, source).imports] == ["runtime"] + ["conditional"] * 2


def test_external_imports_make_no_edges(tmp_path: Path):
    index = _index(tmp_path, {"main.py": "import os\nimport json\nimport requests\n"})
    assert [i.module for i in index.modules["main"].imports] == ["os", "json", "requests"]
    assert list(index.graph.edges) == []
    assert set(index.graph.nodes) == {"main"}


def test_unresolved_imports_are_kept(tmp_path: Path):
    # No repository module matches any part of the name (app is a namespace package here).
    index = _index(tmp_path, {"app/main.py": "from app.missing import x\n"})
    [imp] = index.modules["app.main"].imports
    assert (imp.module, imp.names) == ("app.missing", ("x",))
    assert index.resolve(imp.module, imp.names) == []
    assert list(index.graph.edges) == []


# M5 Phase 5B: the graph keeps every import between two modules, type-only ones included.

TC_HEADER = "from typing import TYPE_CHECKING\n"


def test_type_only_edges_kept_in_graph(tmp_path: Path):
    files = {
        "pkg/__init__.py": "",
        "pkg/a.py": "def f(): pass\n",
        "pkg/b.py": "def g(): pass\n",
        "pkg/only.py": TC_HEADER + "if TYPE_CHECKING:\n    from pkg import a\n",
        "pkg/mixed.py": TC_HEADER
        + "from pkg import b\nif TYPE_CHECKING:\n    from pkg.b import g\n",
    }
    graph = _index(tmp_path, files).get_import_graph()
    only = graph.edges["pkg.only", "pkg.a"]
    assert only["type_only"] is True
    assert [i.kind for i in only["imports"]] == ["type_only"]
    mixed = graph.edges["pkg.mixed", "pkg.b"]
    assert mixed["type_only"] is False
    assert [(i.lineno, i.kind) for i in mixed["imports"]] == [(2, "runtime"), (4, "type_only")]


def test_multiple_imports_keep_every_location(tmp_path: Path):
    files = {
        "pkg/__init__.py": "",
        "pkg/b.py": "def f(): pass\ndef g(): pass\n",
        "pkg/a.py": "import os\nfrom pkg.b import f\n\nimport pkg.b\n\n\nfrom pkg.b import g\n",
    }
    graph = _index(tmp_path, files).get_import_graph()
    assert [e for e in graph.edges if e[0] == "pkg.a"] == [("pkg.a", "pkg.b")]  # one edge
    edge = graph.edges["pkg.a", "pkg.b"]
    assert [i.lineno for i in edge["imports"]] == [2, 4, 7]
    assert edge["lineno"] == 2
    assert edge["type_only"] is False


# M5 Phase 6: parse-failure categories (FE-3, FR11.3).

BAD_FILES = {
    "b_syntax.py": b"def run(x:\n    return x\n",
    "c_encoding.py": b"# coding: nope\nX = 1\n",
    "d_deep.py": ("X = " + "-" * 200_000 + "1\n").encode(),
    "e_newer.py": NEWER["type_default.py"].encode(),  # PEP 696, Python 3.13
}
CATEGORY = {
    "b_syntax.py": {"syntax"},
    "c_encoding.py": {"encoding"},
    "d_deep.py": {"too_deep"},
    # On a 3.12 interpreter the second parse fails too, so newer syntax reads as syntax.
    "e_newer.py": {"newer_syntax"} if sys.version_info >= (3, 13) else {"syntax", "newer_syntax"},
}


@pytest.mark.parametrize("name", sorted(BAD_FILES))
def test_failure_categories(tmp_path: Path, name: str):
    result = _parse(tmp_path, name, BAD_FILES[name])
    assert isinstance(result, ParseFailure)
    assert result.category in FAILURE_CATEGORIES
    assert result.category in CATEGORY[name]
    if name in ("b_syntax.py", "e_newer.py"):
        assert result.line == 1
        assert result.message.startswith("syntax error at line 1")  # texts unchanged


def test_collector_depth_failure_is_too_deep(tmp_path: Path):
    result = _parse(tmp_path, "chain.py", ("X = " + " + ".join(["a"] * 1000) + "\n").encode())
    assert isinstance(result, ParseFailure)
    assert (result.category, result.message) == ("too_deep", "is too deeply nested to parse")


def test_multiple_failures_recorded_independently(tmp_path: Path):
    for name, raw in {"a_valid.py": b"X = 1\n", **BAD_FILES}.items():
        (tmp_path / name).write_bytes(raw)
    index = build_index(tmp_path, ["a_valid.py", *sorted(BAD_FILES, reverse=True)])
    assert list(index.by_path) == ["a_valid.py"]
    assert [f.path for f in index.parse_failures] == sorted(BAD_FILES)
    for failure in index.parse_failures:
        assert failure.category in CATEGORY[failure.path], failure


# M5 Phase 7: M7's check runs before each file; M5 lets what it raises pass up.


def test_build_index_stops_when_check_raises(tmp_path: Path):
    files = {f"m{i}.py": "X = 1\n" for i in range(5)}
    for name, text in files.items():
        (tmp_path / name).write_text(text)
    calls: list[int] = []

    class Stop(Exception):
        pass

    def check():
        calls.append(1)
        if len(calls) > 2:  # two files indexed, then out of time
            raise Stop

    result = None
    with pytest.raises(Stop):
        result = build_index(tmp_path, sorted(files), check=check)
    assert len(calls) == 3 and result is None  # stopped at the third file; nothing returned
    assert len(build_index(tmp_path, sorted(files), check=lambda: None).by_path) == 5


# M5 Phase 8A: the saved index format (plain JSON data, versioned; no trees or source text).

SAVED_FILES = {
    "app/__init__.py": "",
    "app/util.py": "SECRET_TEXT = 'only-in-source'\n\ndef helper(x):\n    return x\n",
    "app/api.py": (
        "from typing import TYPE_CHECKING as TC\n"
        "import app.util as u\n"
        "from app.util import helper\n"
        "from app.missing import nothing\n"
        "try:\n    import ujson\nexcept ImportError:\n    import json\n"
        "if TC:\n    from app import util\n"
        "class Api:\n    def get(self):\n        return helper(1)\n"
    ),
    "app/broken.py": "def run(x:\n",
}


def _saved_round_trip(tmp_path: Path):
    index = _index(tmp_path, SAVED_FILES)
    data = saved_index.to_data(index, "a" * 40, saved_index.exclusions_hash(["venv"]))
    return index, data, saved_index.from_data(json.loads(json.dumps(data)), tmp_path)


def test_round_trip_keeps_structure(tmp_path: Path):
    index, _, loaded = _saved_round_trip(tmp_path)
    assert dict(loaded.by_path) == dict(index.by_path)  # modules, classes, functions, symbols
    assert dict(loaded.modules) == dict(index.modules)
    api = loaded.by_path["app/api.py"]
    assert [(i.module, i.kind) for i in api.imports] == [
        ("typing", "runtime"),
        ("app.util", "runtime"),
        ("app.util", "runtime"),
        ("app.missing", "runtime"),  # unresolved, still kept
        ("ujson", "conditional"),
        ("json", "conditional"),
        ("app", "type_only"),
    ]
    assert api.imports[1].aliases == (("app.util", "u"),)
    assert [m.qualname for m in loaded.get_functions()] == [
        m.qualname for m in index.get_functions()
    ]
    assert loaded.parse_failures == index.parse_failures
    assert sorted(loaded.graph.edges(data=True)) == sorted(index.graph.edges(data=True))
    assert [i.lineno for i in loaded.graph.edges["app.api", "app.util"]["imports"]] == [2, 3, 10]
    assert (loaded.revision, loaded.exclusions_hash) == (
        "a" * 40,
        saved_index.exclusions_hash(["venv"]),
    )
    assert dict(loaded.trees) == {} and dict(loaded.sources) == {}


def test_saved_data_is_plain_json(tmp_path: Path):
    _, data, _ = _saved_round_trip(tmp_path)
    text = json.dumps(data)
    assert data["format"] == saved_index.FORMAT
    assert "only-in-source" not in text and "return helper" not in text  # no source text
    assert "trees" not in data and "sources" not in data


def _break(data: dict, how: str) -> dict:
    data = json.loads(json.dumps(data))
    if how == "format":
        data["format"] = 0
    elif how == "missing_key":
        del data["edges"]
    elif how == "wrong_type":
        data["modules"] = "app/api.py"
    elif how == "wrong_module_field":
        data["modules"][0]["unknown"] = 1
    elif how == "edges_mismatch":
        data["edges"] = data["edges"][1:]
    elif how == "not_an_object":
        data = []
    return data


@pytest.mark.parametrize(
    "how",
    [
        "format",
        "missing_key",
        "wrong_type",
        "wrong_module_field",
        "edges_mismatch",
        "not_an_object",
    ],
)
def test_from_data_rejects_bad_input(tmp_path: Path, how: str):
    _, data, _ = _saved_round_trip(tmp_path)
    with pytest.raises(ValueError):
        saved_index.from_data(_break(data, how), tmp_path)


def test_exclusions_hash_is_canonical():
    digest = saved_index.exclusions_hash(["venv", "tests/**", "docs"])
    assert digest == saved_index.exclusions_hash([" docs", "venv", "tests/**", "venv", ""])
    assert digest != saved_index.exclusions_hash(["venv", "tests/**"])
    assert digest != saved_index.exclusions_hash(["venv", "tests/**", "docs", "build"])
    assert len(digest) == 64  # SHA-256 hex
