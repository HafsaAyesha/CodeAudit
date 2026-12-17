"""Module 5 Phase 1: the Repository Index data model (FE-2, FR11.2; SDS Figure 3.13).

The records name modules, packages, classes, methods, functions, symbols, imports (with their
aliases), source locations, parse failures and the dependency graph. The finished index is
read-only for the analysers, and running every analyser leaves every syntax tree unchanged.
"""

import ast
from dataclasses import FrozenInstanceError
from pathlib import Path

import networkx as nx
import pytest

from app.business.rules.registry import get_analyser
from app.business.services.analysis.analysers import ml as ml_analyser
from app.business.services.analysis.index import ImportInfo, ParseFailure, build_index, parse_file
from app.business.services.analysis.ml_model import parse_manifest
from app.core.config import get_settings
from tests.integration.test_ml import FakePredictor, manifest_data
from tests.integration.test_ml import model_dir as model_dir  # noqa: F401  (fixture)
from tests.unit.test_analysers import LAYERS, context
from tests.unit.test_analysers import sample as sample  # noqa: F401  (fixture)
from tests.unit.test_index_grammar import NEWER, PYTHON_312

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
    assert imports[0] == ImportInfo("json", (), 1, 0, False, ("js",))
    assert imports[1] == ImportInfo("os.path", (), 2, 0, False, (None,))
    assert imports[3] == ImportInfo("shop.util", ("slug", "clean"), 4, 1, False, (None, "tidy"))
    assert imports[4] == ImportInfo("decimal", ("Decimal",), 6, 0, True, (None,))


def test_parse_failures_and_graph(index):
    assert [(f.path, f.line) for f in index.parse_failures] == [("shop/broken.py", 1)]
    assert "shop/broken.py" not in index.by_path
    graph = index.get_import_graph()
    assert set(graph.nodes) == {"shop", "shop.models", "shop.util"}
    assert list(graph.edges(data=True)) == [("shop.models", "shop.util", {"lineno": 4})]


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
