"""Module 8 Phase 1: the STATIC rule catalogue and the analyser skeleton.

These check the frame every rule relies on: the 24 approved rules, the registry entry, the
standard context, covered files, rule enablement and the validation in the central add()
helper. Detection itself is tested in test_static_engine.py.
"""

import ast
import textwrap
from pathlib import Path

import pytest

from app.business.rules.catalogue import RULES, RULES_BY_ID, SEVERITIES
from app.business.rules.registry import get_analyser
from app.business.services.analysis.analysers import _ast_checks, static
from app.business.services.analysis.base import Analyser, AnalyserResult
from tests.support.analysers import context, write

APPROVED = {
    "CA-SEC-001": ("Security", "Unsafe code execution", "CRITICAL"),
    "CA-SEC-002": ("Security", "SQL injection pattern", "HIGH"),
    "CA-SEC-003": ("Security", "Command injection pattern", "HIGH"),
    "CA-SEC-004": ("Security", "Hardcoded secret", "CRITICAL"),
    "CA-SEC-005": ("Security", "Unsafe deserialization", "HIGH"),
    "CA-SEC-006": ("Security", "Weak hash function", "MEDIUM"),
    "CA-SEC-007": ("Security", "Insecure randomness", "MEDIUM"),
    "CA-SEC-008": ("Security", "TLS verification disabled", "HIGH"),
    "CA-BUG-001": ("Code defect", "Undefined name", "HIGH"),
    "CA-BUG-002": ("Code defect", "Unknown attribute", "HIGH"),
    "CA-BUG-003": ("Code defect", "Wrong number of arguments", "HIGH"),
    "CA-BUG-004": ("Code defect", "Unexpected keyword argument", "HIGH"),
    "CA-BUG-005": ("Code defect", "Type mismatch", "MEDIUM"),
    "CA-BUG-006": ("Code defect", "Inconsistent return", "MEDIUM"),
    "CA-BUG-007": ("Code defect", "Unreachable code", "LOW"),
    "CA-BUG-008": ("Code defect", "Used before assignment", "HIGH"),
    "CA-BUG-009": ("Code defect", "Unresolved local import", "MEDIUM"),
    "CA-BUG-010": ("Code defect", "Identity comparison with literal", "MEDIUM"),
    "CA-BUG-011": ("Code defect", "Constant condition", "MEDIUM"),
    "CA-REL-001": ("Reliability", "Bare except", "LOW"),
    "CA-REL-002": ("Reliability", "Swallowed exception", "MEDIUM"),
    "CA-REL-003": ("Reliability", "Resource not closed", "MEDIUM"),
    "CA-REL-004": ("Reliability", "Mutable default argument", "MEDIUM"),
    "CA-REL-005": ("Reliability", "Exception lost in finally", "MEDIUM"),
}
ALL_OFF = {rule: {"enabled": False} for rule in APPROVED}
DEFECTS = "def f(x, items=[]):\n    try:\n        return eval(x)\n    except:\n        pass\n"


def test_exactly_the_24_approved_static_rules_are_registered():
    """ATC-87."""
    static_rules = [r for r in RULES if r.analyser == "STATIC"]
    assert len(static_rules) == 24
    assert {r.id for r in static_rules} == set(APPROVED)
    by_category = [r.category for r in static_rules]
    assert by_category.count("Security") == 8
    assert by_category.count("Code defect") == 11
    assert by_category.count("Reliability") == 5


@pytest.mark.parametrize("rule_id", sorted(APPROVED))
def test_each_rule_has_its_approved_metadata(rule_id):
    """ATC-88."""
    rule = RULES_BY_ID[rule_id]
    category, name, severity = APPROVED[rule_id]
    assert (rule.analyser, rule.category, rule.name, rule.severity) == (
        "STATIC",
        category,
        name,
        severity,
    )
    assert severity in SEVERITIES
    assert rule.description and rule.description[0] != " "


def test_static_is_resolved_through_the_registry():
    analyser = get_analyser("STATIC")
    assert isinstance(analyser, static.StaticAnalyser)
    assert isinstance(analyser, Analyser)
    assert analyser.id == "STATIC"
    assert analyser.available() == (True, None)


def test_an_empty_repository_gives_a_valid_empty_result(tmp_path, monkeypatch):
    monkeypatch.setattr(static, "run_module", lambda *a, **k: pytest.fail("no tool needed"))
    result = get_analyser("STATIC").run(context(tmp_path, architecture={}))
    assert isinstance(result, AnalyserResult)
    assert result.findings == []
    assert result.covered_files == []


def test_the_standard_context_is_accepted_and_every_target_is_covered(tmp_path):
    write(tmp_path, {"pkg/__init__.py": "", "pkg/a.py": "x = 1\n"})
    ctx = context(tmp_path, architecture={})
    result = get_analyser("STATIC").run(ctx)
    assert result.findings == []
    assert sorted(result.covered_files) == ["pkg/__init__.py", "pkg/a.py"]


def test_covered_files_exclude_unparsable_and_unknown_targets(tmp_path):
    write(tmp_path, {"ok.py": "x = 1\n", "broken.py": "def f(:\n"})
    ctx = context(tmp_path, architecture={})
    ctx.target_files = ("ok.py", "broken.py", "missing.py", "notes.txt")
    result = get_analyser("STATIC").run(ctx)
    assert result.covered_files == ["ok.py"]
    assert {f.file_path for f in result.findings} <= {"ok.py"}


def test_disabled_rules_cannot_produce_findings(tmp_path):
    write(tmp_path, {"m.py": DEFECTS})
    enabled = get_analyser("STATIC").run(context(tmp_path, architecture={}))
    assert {"CA-SEC-001", "CA-REL-001", "CA-REL-002", "CA-REL-004"} <= {
        f.rule_id for f in enabled.findings
    }
    off = get_analyser("STATIC").run(context(tmp_path, rule_settings=ALL_OFF, architecture={}))
    assert off.findings == []
    assert off.covered_files == ["m.py"]  # still analysed, just nothing enabled


def test_one_disabled_rule_leaves_the_others(tmp_path):
    write(tmp_path, {"m.py": DEFECTS})
    settings = {"CA-SEC-001": {"enabled": False}}
    found = get_analyser("STATIC").run(context(tmp_path, rule_settings=settings, architecture={}))
    rules = {f.rule_id for f in found.findings}
    assert "CA-SEC-001" not in rules
    assert "CA-REL-004" in rules


def test_findings_keep_location_evidence_and_canonical_ids(tmp_path):
    write(tmp_path, {"m.py": DEFECTS})
    findings = get_analyser("STATIC").run(context(tmp_path, architecture={})).findings
    for f in findings:
        assert f.rule_id in APPROVED
        assert f.file_path == "m.py"
        assert f.line_start is not None and f.line_start >= 1
        assert f.line_end is None or f.line_end >= f.line_start
        assert f.message
        assert f.evidence["snippet"]["code"] and f.evidence["sources"]
        assert f.confidence is None
    # One finding per rule occurrence: no duplicate (rule, file, line).
    keys = [(f.rule_id, f.file_path, f.line_start) for f in findings]
    assert len(keys) == len(set(keys))


@pytest.mark.parametrize(
    ("rule_id", "line", "message", "error"),
    [
        ("CA-ARCH-001", 1, "m", "not a STATIC rule ID"),
        ("B102", 1, "m", "not a STATIC rule ID"),
        ("CA-SEC-001", 0, "m", "has line 0"),
        ("CA-SEC-001", 1, "", "has no message"),
    ],
)
def test_the_add_helper_rejects_malformed_findings(
    tmp_path, monkeypatch, rule_id, line, message, error
):
    write(tmp_path, {"m.py": "x = 1\n"})
    node = ast.parse("x = 1").body[0]
    node.lineno = node.end_lineno = line
    monkeypatch.setattr(
        _ast_checks, "check", lambda tree: [_ast_checks.Hit(rule_id, node, message)]
    )
    with pytest.raises(ValueError, match=error):
        get_analyser("STATIC").run(context(tmp_path, architecture={}))


def test_the_skeleton_adds_no_database_or_direct_file_io_to_business():
    source = Path(static.__file__).read_text(encoding="utf-8")
    imported = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.ImportFrom):
            imported.add(node.module or "")
        elif isinstance(node, ast.Import):
            imported.update(a.name for a in node.names)
    assert not [m for m in imported if m.startswith(("app.persistence.database", "sqlalchemy"))]
    assert not [m for m in imported if m.startswith("app.persistence.repositories")]
    # File access goes through persistence modules only (also enforced for all of business
    # by tests/architecture/test_layers.py::test_business_does_no_direct_file_io).
    from tests.architecture.test_layers import _direct_io

    assert _direct_io(textwrap.dedent(source)) == []
