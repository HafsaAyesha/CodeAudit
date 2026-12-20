"""Module 5 Phase 3: files are parsed with the Python 3.12 grammar (OE-10, SRS Table 2.22).

Syntax newer than Python 3.12 is a parse failure (FR11.3), whichever interpreter runs the
worker. Syntax that Python 3.12 accepts is indexed as before.
"""

import sys
from pathlib import Path

import pytest

from app.business.services.analysis.index import PYTHON_GRAMMAR, build_index, parse_file

# Syntax that only Python 3.12 or older accepts in full; each must be indexed.
PYTHON_312 = {
    "type_alias.py": "type Pair[T] = tuple[T, T]\n",  # PEP 695 (3.12)
    "generic_def.py": "def first[T](items: list[T]) -> T:\n    return items[0]\n",
    "generic_class.py": "class Box[T]:\n    def get(self) -> T: ...\n",
    "fstring.py": "names = ['a']\nmessage = f\"{', '.join(names)}\"\n",  # PEP 701 (3.12)
    "match.py": "match command:\n    case [x, y]:\n        pass\n    case _:\n        pass\n",
    "except_star.py": "try:\n    pass\nexcept* ValueError:\n    pass\n",  # 3.11
    "walrus.py": "if (n := 10) > 5:\n    pass\n",  # 3.8
}

# Syntax added after Python 3.12; each must be a parse failure.
NEWER = {
    "type_default.py": "def f[T = int](x: T) -> T:\n    return x\n",  # PEP 696 (3.13)
    "except_no_parens.py": "try:\n    pass\nexcept ValueError, TypeError:\n    pass\n",  # 3.14
    "template_string.py": "name = 'x'\ngreeting = t'hello {name}'\n",  # PEP 750 (3.14)
}


def _write(root: Path, files: dict[str, str]) -> list[str]:
    for name, source in files.items():
        (root / name).write_text(source)
    return sorted(files)


def test_the_grammar_is_python_312():
    assert PYTHON_GRAMMAR == (3, 12)


def test_python_312_syntax_is_indexed(tmp_path: Path):
    """ATC-85."""
    index = build_index(tmp_path, _write(tmp_path, PYTHON_312))
    assert index.parse_failures == ()
    assert sorted(index.by_path) == sorted(PYTHON_312)
    assert [f.qualname for f in index.by_path["generic_def.py"].functions] == ["first"]
    assert [c.name for c in index.by_path["generic_class.py"].classes] == ["Box"]


@pytest.mark.parametrize("name", sorted(NEWER))
def test_syntax_newer_than_312_is_a_parse_failure(tmp_path: Path, name: str):
    """ATC-86."""
    _write(tmp_path, {name: NEWER[name]})
    result = parse_file(tmp_path, name)
    assert not isinstance(result, tuple)
    assert result.path == name
    assert result.line is not None
    assert "at line" in result.message


@pytest.mark.skipif(sys.version_info < (3, 13), reason="the 3.12 parser has no newer grammar")
def test_newer_interpreter_reports_newer_syntax(tmp_path: Path):
    """On Python 3.13+, the 3.12 grammar is enforced by feature_version, and the message says so."""
    _write(tmp_path, {"type_default.py": NEWER["type_default.py"]})
    result = parse_file(tmp_path, "type_default.py")
    assert not isinstance(result, tuple)
    assert result.message == "syntax error at line 1 (syntax newer than Python 3.12)"


def test_newer_syntax_does_not_stop_the_index(tmp_path: Path):
    """FR11.3: the newer file is recorded and skipped, and the other files are indexed."""
    files = {"ok.py": "import newer\n", **NEWER}
    index = build_index(tmp_path, _write(tmp_path, files))
    assert sorted(f.path for f in index.parse_failures) == sorted(NEWER)
    assert list(index.by_path) == ["ok.py"]
    assert "type_default.py" not in index.trees
