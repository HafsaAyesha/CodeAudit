"""Module 5 Phases 8 and 9: the saved Repository Index and its incremental update (FR11.4).

No database: these tests cover the JSON format and build_index with saved entries. The scan
workflow, storage and project columns are covered in
tests/integration/repository_parser/test_saved_index.py.
"""

import gzip
import json
from pathlib import Path

from app.business.services.analysis import saved_index
from app.business.services.analysis.index import build_index

BASE = {
    "app/__init__.py": "",
    "app/db.py": "class Repo:\n    def get(self):\n        return 1\n",
    "app/api.py": "from .db import Repo\n\n\ndef handler():\n    return Repo().get()\n",
    "app/util.py": "def helper(x):\n    return x\n",
    "app/old.py": "import app.util\n",
}


def _tree(root: Path, files: dict[str, str]) -> list[str]:
    for rel, text in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    return sorted(files)


def _saved(root: Path, files: dict[str, str]):
    """Index ``files`` in ``root`` and return the entries as a later scan would load them."""
    index = build_index(root, _tree(root, files))
    return saved_index.decode(saved_index.encode(index, "a" * 40))


def _summary(index):
    """What analysers see: entries, failures and dependency graph."""
    return (
        {
            p: (m.name, m.sha1, m.imports, m.classes, m.functions, m.symbols)
            for p, m in index.by_path.items()
        },
        [(f.path, f.message) for f in index.parse_failures],
        sorted(index.graph.edges),
    )


def test_encode_decode_round_trip(tmp_path: Path):
    index = build_index(tmp_path, _tree(tmp_path, BASE))
    raw = saved_index.encode(index, "a" * 40)
    data = json.loads(gzip.decompress(raw))  # saved as gzip JSON (Phase 8A)
    assert data["format"] == saved_index.FORMAT
    assert data["grammar"] == [3, 12]
    assert data["revision"] == "a" * 40
    assert ["app.api", "app.db", [1], False] in data["edges"]  # the graph is saved too
    assert saved_index.decode(raw) == index.by_path


def _gz(data) -> bytes:
    return gzip.compress(json.dumps(data).encode())


def test_unreadable_or_other_format_is_not_used():
    assert saved_index.decode(b"not gzip") is None
    assert saved_index.decode(gzip.compress(b"not json")) is None
    assert saved_index.decode(_gz([])) is None
    assert saved_index.decode(_gz({"format": 999, "grammar": [3, 12]})) is None
    assert saved_index.decode(_gz({"format": saved_index.FORMAT, "grammar": [3, 13]})) is None
    bad = {
        "format": saved_index.FORMAT,
        "grammar": [3, 12],
        "revision": None,
        "exclusions_hash": None,
        "modules": [{"path": "a.py", "unknown": 1}],
        "parse_failures": [],
        "edges": [],
    }
    assert saved_index.decode(_gz(bad)) is None


def test_exclusions_hash_ignores_order_and_blanks():
    a = saved_index.exclusions_hash(["venv", "tests/**", " "])
    assert a == saved_index.exclusions_hash(["tests/**", "venv"])
    assert a != saved_index.exclusions_hash(["venv"])


def test_unchanged_entries_are_reused_and_changed_ones_reindexed(tmp_path: Path):
    saved = _saved(tmp_path, BASE)
    # The diff: api.py modified (now imports util), new.py added, old.py deleted,
    # db.py renamed to store.py (and api.py's import follows it).
    head = dict(BASE)
    del head["app/old.py"]
    head["app/store.py"] = head.pop("app/db.py")
    head["app/api.py"] = "from .store import Repo\nfrom .util import helper\n"
    head["app/new.py"] = "X = 1\n"
    (tmp_path / "app/old.py").unlink()
    (tmp_path / "app/db.py").unlink()
    paths = _tree(tmp_path, head)
    changed = {"app/api.py", "app/new.py", "app/store.py"}

    index = build_index(tmp_path, paths, saved=saved, changed=changed)

    assert sorted(index.reindexed) == sorted(changed)
    assert index.by_path["app/util.py"] is saved["app/util.py"]  # reused, not rebuilt
    assert index.by_path["app/__init__.py"] is saved["app/__init__.py"]
    assert "app/old.py" not in index.by_path and "app.old" not in index.modules
    assert "app/db.py" not in index.by_path and "app.db" not in index.modules
    assert ("app.api", "app.store") in index.graph.edges
    assert ("app.api", "app.util") in index.graph.edges
    assert ("app.old", "app.util") not in index.graph.edges
    # Every file still has its syntax tree and source for the analysers.
    assert sorted(index.trees) == paths and sorted(index.sources) == paths
    # The result is what a full build gives.
    assert _summary(index) == _summary(build_index(tmp_path, paths))


def test_a_file_outside_the_change_set_with_new_content_is_reindexed(tmp_path: Path):
    """A three-dot compare can miss a change, so the content hash decides too."""
    saved = _saved(tmp_path, BASE)
    _tree(tmp_path, {"app/util.py": "def helper(x, y):\n    return x + y\n"})
    paths = sorted(BASE)
    index = build_index(tmp_path, paths, saved=saved, changed=set())
    assert list(index.reindexed) == ["app/util.py"]
    assert [f.args for f in index.by_path["app/util.py"].functions] == [("x", "y")]
    assert _summary(index) == _summary(build_index(tmp_path, paths))


def test_parse_failures_are_found_again(tmp_path: Path):
    saved = _saved(tmp_path, BASE)
    _tree(tmp_path, {"app/util.py": "def helper(:\n"})
    index = build_index(tmp_path, sorted(BASE), saved=saved, changed={"app/util.py"})
    assert [f.path for f in index.parse_failures] == ["app/util.py"]
    assert "app/util.py" not in index.by_path


def test_without_a_saved_index_everything_is_indexed(tmp_path: Path):
    paths = _tree(tmp_path, BASE)
    index = build_index(tmp_path, paths, saved=None, changed={"app/api.py"})
    assert list(index.reindexed) == paths


def test_round_trip_keeps_aliases_and_import_kinds(tmp_path: Path):
    files = {
        "app/__init__.py": "",
        "app/util.py": "X = 1\n",
        "app/api.py": (
            "from typing import TYPE_CHECKING as TC\n"
            "import app.util as u\n"
            "from app.util import X as Y\n"
            "try:\n    import ujson\nexcept ImportError:\n    import json\n"
            "if TC:\n    from decimal import Decimal\n"
        ),
    }
    index = build_index(tmp_path, _tree(tmp_path, files))
    decoded = saved_index.decode(saved_index.encode(index, "a" * 40))
    assert decoded == index.by_path
    imports = decoded["app/api.py"].imports
    assert imports[1].aliases == (("app.util", "u"),)
    assert [i.kind for i in imports] == ["runtime"] * 3 + ["conditional"] * 2 + ["type_only"]
