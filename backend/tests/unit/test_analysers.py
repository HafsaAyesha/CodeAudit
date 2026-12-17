"""The real analysers on a small repository with known problems (tests/fixtures/sample_repo)."""

import shutil
from pathlib import Path

import pytest

from app.business.rules.catalogue import DEFAULT_THRESHOLDS
from app.business.rules.registry import availability, get_analyser
from app.business.services.analysis.base import AnalysisContext
from app.business.services.analysis.index import build_index

SAMPLE = Path(__file__).parents[1] / "fixtures" / "sample_repo"
LAYERS = {
    "layers": [{"name": "API", "paths": ["app/api"]}, {"name": "DB", "paths": ["app/db"]}],
    "allowed": [["API", "DB"]],
}


def context(root: Path, rule_settings=None, thresholds=None, architecture=None, targets=None):
    files = sorted(str(p.relative_to(root)) for p in root.rglob("*.py"))
    index = build_index(root, files)
    return AnalysisContext(
        root=root,
        index=index,
        target_files=tuple(targets or files),
        rule_settings=rule_settings or {},
        thresholds={**DEFAULT_THRESHOLDS, **(thresholds or {})},
        architecture=architecture if architecture is not None else LAYERS,
    )


def found(analyser: str, ctx: AnalysisContext) -> dict[tuple[str, str, int | None], object]:
    result = get_analyser(analyser).run(ctx)
    assert set(result.covered_files) == set(ctx.target_files)
    return {(f.rule_id, f.file_path, f.line_start): f for f in result.findings}


@pytest.fixture(scope="module")
def sample(tmp_path_factory) -> Path:
    root = tmp_path_factory.mktemp("repo")
    shutil.copytree(SAMPLE, root, dirs_exist_ok=True)
    return root


@pytest.fixture(scope="module")
def static(sample):
    return found("STATIC", context(sample))


# What each tool prints when it finds nothing, for tests that replace the tools. Bandit,
# detect-secrets and Pylint always print a JSON document; mypy prints nothing.
CLEAN_TOOL_OUTPUT = {
    "bandit": '{"errors": [], "results": []}',
    "detect_secrets": '{"results": {}}',
    "pylint": "[]",
    "mypy": "",
}


def write(root: Path, files: dict[str, str]) -> Path:
    for rel, text in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    return root


def test_registry_reports_availability():
    available = availability()
    assert available["STATIC"] == (True, None)
    assert available["ARCHITECTURE"] == (True, None)
    assert available["SE_STANDARDS"] == (True, None)
    assert available["ML"][0] is False


V = "app/api/views.py"


@pytest.mark.parametrize(
    ("rule", "line"),
    [
        ("CA-BUG-009", 9),
        ("CA-SEC-004", 11),
        ("CA-SEC-001", 15),
        ("CA-SEC-003", 16),
        ("CA-SEC-003", 17),
        ("CA-SEC-005", 18),
        ("CA-SEC-005", 19),
        ("CA-SEC-006", 20),
        ("CA-SEC-007", 21),
        ("CA-SEC-008", 22),
        ("CA-SEC-002", 23),
        ("CA-REL-003", 24),
        ("CA-BUG-010", 25),
        ("CA-REL-001", 29),
        ("CA-REL-002", 29),
        ("CA-REL-004", 34),
        ("CA-BUG-006", 34),
        ("CA-BUG-001", 37),
        ("CA-BUG-005", 41),
        ("CA-REL-005", 48),
        ("CA-BUG-007", 49),
    ],
)
def test_static_rules(static, rule, line):
    assert (rule, V, line) in static


def test_static_merges_tool_and_ast_results(static):
    sources = static[("CA-SEC-001", V, 15)].evidence["sources"]
    assert "ast" in sources and "bandit:B307" in sources


def test_detect_secrets_reports_the_hardcoded_key(static):
    """FR13 / SI-6: detect-secrets runs in Module 8 and its hit is merged into CA-SEC-004."""
    assert "detect-secrets" in static[("CA-SEC-004", V, 11)].evidence["sources"]


def test_secret_is_redacted_in_evidence(static):
    code = static[("CA-SEC-004", V, 11)].evidence["snippet"]["code"]
    assert "fake-key-for-tests" not in code
    assert '"***"' in code


def test_disabled_rule_skips_its_tool(sample):
    ctx = context(sample, rule_settings={"CA-BUG-005": {"enabled": False}})
    assert not [k for k in found("STATIC", ctx) if k[0] == "CA-BUG-005"]


def test_only_target_files_are_reported(sample):
    ctx = context(sample, targets=["app/db/models.py"])
    assert all(path == "app/db/models.py" for _, path, _ in found("STATIC", ctx))


def test_repository_config_cannot_load_plugins(tmp_path):
    """Tool configuration inside the analysed repository is ignored (no code execution)."""
    marker = tmp_path / "pwned"
    write(
        tmp_path,
        {
            "evil_plugin.py": (
                f"open({str(marker)!r}, 'w').write('x')\ndef register(linter): pass\n"
            ),
            "pylintrc": "[MAIN]\nload-plugins=evil_plugin\ninit-hook=import evil_plugin\n",
            "mypy.ini": "[mypy]\nplugins = evil_plugin.py\n",
            "setup.cfg": "[mypy]\nplugins = evil_plugin.py\n",
            "app.py": "x: int = 'a'\n",
        },
    )
    result = found("STATIC", context(tmp_path, architecture={}))
    assert not marker.exists()
    assert ("CA-BUG-005", "app.py", 1) in result


def test_mypy_handles_duplicate_module_names(tmp_path):
    write(
        tmp_path,
        {
            "scripts/a/run.py": "def f() -> int:\n    return 'x'\n",
            "scripts/b/run.py": "def g() -> str:\n    return 1\n",
        },
    )
    result = found("STATIC", context(tmp_path, architecture={}))
    assert ("CA-BUG-005", "scripts/a/run.py", 2) in result
    assert ("CA-BUG-005", "scripts/b/run.py", 2) in result


def test_clean_code_has_no_static_findings(tmp_path):
    write(
        tmp_path,
        {
            "app/__init__.py": "",
            "app/core.py": (
                "import secrets\n\n\n"
                "def make_token() -> str:\n"
                "    token = secrets.token_hex(16)\n"
                "    return token\n\n\n"
                "def read(path: str) -> str:\n"
                "    with open(path) as fh:\n"
                "        return fh.read()\n"
            ),
        },
    )
    assert found("STATIC", context(tmp_path, architecture={})) == {}


# ------------------------------------------------------------------ architecture


def test_architecture_rules(sample):
    result = found("ARCHITECTURE", context(sample))
    forbidden = result[("CA-ARCH-001", "app/db/models.py", 1)]
    assert forbidden.evidence["from_layer"] == "DB" and forbidden.evidence["to_layer"] == "API"
    assert ("CA-ARCH-002", V, 8) in result
    cycle = result[("CA-ARCH-003", V, 8)]
    assert cycle.evidence["modules"] == ["app.api.views", "app.db.models"]
    # The allowed direction API -> DB is not reported.
    assert not [k for k in result if k[0] == "CA-ARCH-001" and k[1] == V]


def test_without_layers_only_module_cycles(sample):
    result = found("ARCHITECTURE", context(sample, architecture={}))
    assert {k[0] for k in result} == {"CA-ARCH-003"}


def test_type_checking_imports_are_not_cycles(tmp_path):
    write(
        tmp_path,
        {
            "pkg/__init__.py": "",
            "pkg/a.py": "from pkg import b\n",
            "pkg/b.py": (
                "from typing import TYPE_CHECKING\nif TYPE_CHECKING:\n    from pkg import a\n"
            ),
        },
    )
    assert found("ARCHITECTURE", context(tmp_path, architecture={})) == {}


def test_aliased_type_checking_is_not_a_cycle(tmp_path):
    write(
        tmp_path,
        {
            "pkg/__init__.py": "",
            "pkg/a.py": "from pkg import b\n",
            "pkg/b.py": "from typing import TYPE_CHECKING as TC\nif TC:\n    from pkg import a\n",
        },
    )
    assert found("ARCHITECTURE", context(tmp_path, architecture={})) == {}


def test_cycle_line_is_a_runtime_import(tmp_path):
    # The graph edge a -> b also holds a type-only import on an earlier line; the cycle is
    # still reported at the runtime import, as before M5 kept type-only imports.
    write(
        tmp_path,
        {
            "pkg/__init__.py": "",
            "pkg/a.py": (
                "from typing import TYPE_CHECKING\nif TYPE_CHECKING:\n    from pkg.b import x\n"
                "from pkg import b\n"
            ),
            "pkg/b.py": "from pkg import a\nx = 1\n",
        },
    )
    result = found("ARCHITECTURE", context(tmp_path, architecture={}))
    assert set(result) == {("CA-ARCH-003", "pkg/a.py", 4)}


# ------------------------------------------------------------------ SE standards


def test_se_rules_on_sample(sample):
    result = found("SE_STANDARDS", context(sample))
    rules = {k[0] for k in result}
    assert {"CA-SE-006", "CA-SE-008", "CA-SE-009", "CA-SE-010", "CA-SE-011"} <= rules
    assert ("CA-SE-010", "app/db/models.py", 4) in result
    assert ("CA-SE-009", V, 8) in result
    # PEP 8 layout (line 56 has E225). The bare except on line 29 is CA-REL-001 in Module 8,
    # so Module 12 does not report its E722 as well.
    style = {f.evidence["code"]: line for (r, p, line), f in result.items() if r == "CA-SE-011"}
    assert style.get("E225") == 56 and "E722" not in style


def test_size_nesting_and_complexity_limits(tmp_path):
    deep = (
        "def deep(x):\n"
        "    if x:\n"
        "        for i in x:\n"
        "            while i:\n"
        "                if i > 1:\n"
        "                    if i > 2:\n"
        "                        if i > 3:\n"
        "                            return i\n"
        "    return 0\n"
    )
    branches = (
        "def branchy(x):\n"
        + "".join(f"    if x == {i}:\n        return {i}\n" for i in range(12))
        + "    return -1\n"
    )
    long_func = "def long():\n" + "    x = 1\n" * 60 + "    return x\n"
    write(tmp_path, {"m.py": '"""Doc."""\n' + deep + branches + long_func})
    ctx = context(tmp_path, architecture={})
    result = found("SE_STANDARDS", ctx)
    assert ("CA-SE-004", "m.py", 8) in result  # the deepest block
    assert ("CA-SE-005", "m.py", 11) in result
    assert ("CA-SE-001", "m.py", 37) in result
    assert result[("CA-SE-001", "m.py", 37)].evidence["length"] == 62
    loose = context(
        tmp_path,
        architecture={},
        thresholds={"max_nesting": 9, "max_complexity": 50, "max_function_lines": 100},
    )
    rules = {k[0] for k in found("SE_STANDARDS", loose)}
    assert not rules & {"CA-SE-001", "CA-SE-004", "CA-SE-005"}


def test_duplicate_code(tmp_path):
    block = "".join(f"    total = total + values[{i}] * {i}\n" for i in range(6))
    write(
        tmp_path,
        {
            "a.py": "def one(values):\n    total = 0\n" + block + "    return total\n",
            "b.py": "def two(values):\n    total = 0\n" + block + "    return total\n",
        },
    )
    result = found("SE_STANDARDS", context(tmp_path, architecture={}))
    dups = [f for k, f in result.items() if k[0] == "CA-SE-007"]
    assert {f.file_path for f in dups} == {"a.py", "b.py"}
    a = next(f for f in dups if f.file_path == "a.py")
    assert a.evidence["duplicate_of"] == {"file": "b.py", "line": 2}


def test_style_is_grouped_per_code(tmp_path):
    write(tmp_path, {"s.py": '"""Doc."""\nx=1\ny=2\nz = [1,2]\n'})
    result = found("SE_STANDARDS", context(tmp_path, architecture={}))
    e225 = result[("CA-SE-011", "s.py", 2)]
    assert e225.evidence["code"] == "E225" and e225.evidence["count"] == 2
    assert e225.evidence["lines"] == [2, 3]


def test_docstring_targets_follow_thresholds(tmp_path):
    write(tmp_path, {"d.py": "class A:\n    def run(self):\n        pass\n"})
    none = context(tmp_path, architecture={}, thresholds={"docstrings_required": []})
    assert not [k for k in found("SE_STANDARDS", none) if k[0] == "CA-SE-006"]
    every = context(
        tmp_path,
        architecture={},
        thresholds={"docstrings_required": ["MODULE", "CLASS", "PUBLIC_FUNCTION", "METHOD"]},
    )
    lines = {k[2] for k in found("SE_STANDARDS", every) if k[0] == "CA-SE-006"}
    assert lines == {1, 2}  # module and class share line 1; method on line 2
