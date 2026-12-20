"""Module 5: exclusion matching, module names and a small index with a parse failure.

Moved from tests/integration/test_scans.py (test names unchanged); the rest of that file tests
the Module 7 scan pipeline and is kept in tests/outside_scope/integration/test_scans.py.
"""

from pathlib import Path

import pytest

from app.business.services.analysis.exclusions import is_excluded
from app.business.services.analysis.index import build_index, module_name_for


@pytest.mark.parametrize(
    ("path", "patterns", "excluded"),
    [
        ("venv/lib/x.py", ["venv"], True),
        ("app/venv/x.py", ["venv"], True),
        ("app/venvs/x.py", ["venv"], False),
        ("app/migrations/0001.py", ["app/migrations/"], True),
        ("tests/fixtures/a/b.py", ["tests/fixtures/**"], True),
        ("tests/test_a.py", ["tests/fixtures/**"], False),
        ("app/models_pb2.py", ["*_pb2.py"], True),
        ("app/main.py", ["", "build"], False),
    ],
)
def test_exclusions(path, patterns, excluded):
    assert is_excluded(path, patterns) is excluded


def test_module_names():
    assert module_name_for("app/services/billing.py") == ("app.services.billing", False)
    assert module_name_for("app/__init__.py") == ("app", True)


def test_index_resolves_imports_and_records_parse_failures(tmp_path: Path):
    (tmp_path / "app").mkdir()
    (tmp_path / "app/__init__.py").write_text("")
    (tmp_path / "app/db.py").write_text("class Repo:\n    def get(self):\n        return 1\n")
    (tmp_path / "app/api.py").write_text("from .db import Repo\nimport app.db\n")
    (tmp_path / "app/broken.py").write_text("def x(:\n")
    paths = ["app/__init__.py", "app/db.py", "app/api.py", "app/broken.py"]
    index = build_index(tmp_path, paths)
    assert [f.path for f in index.parse_failures] == ["app/broken.py"]
    assert "app/broken.py" not in index.by_path
    edges = {(a, b) for a, b, _ in index.import_edges()}
    assert ("app.api", "app.db") in edges
    db_module = index.by_path["app/db.py"]
    assert [c.qualname for c in db_module.classes] == ["Repo"]
    assert "Repo.get" in [f.qualname for f in db_module.functions]
