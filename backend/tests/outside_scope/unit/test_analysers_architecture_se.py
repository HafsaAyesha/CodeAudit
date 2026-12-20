"""The analyser registry and the real ARCHITECTURE (M11) and SE_STANDARDS (M12) analysers.

Outside the 30% scope. Split from tests/unit/test_analysers.py (test names unchanged); the
helpers are in tests/support/analysers.py.
"""

from app.business.rules.registry import availability
from tests.support.analysers import (  # noqa: F401  (fixtures)
    CLEAN_TOOL_OUTPUT,
    LAYERS,
    SAMPLE,
    context,
    found,
    sample,
    static,
    write,
)


def test_registry_reports_availability():
    available = availability()
    assert available["STATIC"] == (True, None)
    assert available["ARCHITECTURE"] == (True, None)
    assert available["SE_STANDARDS"] == (True, None)
    assert available["ML"][0] is False


V = "app/api/views.py"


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
