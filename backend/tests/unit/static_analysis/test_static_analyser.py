"""Module 8: the real STATIC analyser on a small repository with known problems.

Split from tests/unit/test_analysers.py (test names unchanged); the helpers are in
tests/support/analysers.py. The ARCHITECTURE and SE_STANDARDS tests from the same file are
outside the 30% scope and kept in tests/outside_scope/unit/test_analysers_architecture_se.py.
"""

import pytest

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
