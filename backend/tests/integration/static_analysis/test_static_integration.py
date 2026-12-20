"""Module 8 Phase 10: STATIC inside the real scan and fix-validation workflows.

M5 (index) -> M8 (STATIC) -> M7 (orchestrator) -> M13 (aggregator), and M4 (fix validation)
calling the same analyser on patched code. Every test uses the real StaticAnalyser and its
real tools. Fixture code that would write a marker file if it were ever imported or run
shows that no repository code is executed.
"""

import ast
from pathlib import Path

import pytest
from sqlalchemy import select

from app.business.entities import Scan as ScanEntity
from app.business.services.analysis import index as index_module
from app.business.services.analysis.analysers import static
from app.business.services.analysis.base import AnalysisContext, RawFinding
from app.business.workflows import fix_validation
from app.business.workflows import scan as scan_workflow
from app.persistence.database.models import Finding
from app.persistence.database.models.scan import AnalyserRun
from app.persistence.static_tools.runner import ToolError
from tests.functional.repository_integration.test_github import gh as gh  # noqa: F401  (fixture)
from tests.integration.static_analysis.test_static_pipeline import coverage
from tests.outside_scope.integration.test_ai_fixes import add_key, fake, fix_inline  # noqa: F401
from tests.outside_scope.integration.test_diff_scans import FILES, github_project, start
from tests.outside_scope.integration.test_diff_scans import repo_gh as repo_gh  # noqa: F401  (fixture)
from tests.outside_scope.integration.test_scans import (
    findings,
    inline_real,
    new_version,
    scan,
    upload_project,
)
from tests.outside_scope.integration.test_validation import (
    answer,
    latest,
    validate,
    validate_inline,
)
from tests.support.analysers import context, write

assert inline_real and fake and fix_inline and validate_inline  # fixtures used by name

EVAL = b"def run(x):\n    return eval(x)\n"
CLEAN = b"def run(x):\n    return int(x)\n"
BROKEN = b"def run(x:\n    return eval(x)\n"


def marker_module(marker: Path) -> bytes:
    """Code that leaves a file behind if anything imports or runs it."""
    return f'from pathlib import Path\n\nPath(r"{marker}").write_text("ran")\n'.encode()


def runs(result: dict) -> dict[str, dict]:
    return {r["analyser"]: r for r in result["analyser_runs"]}


# 1. M5 index: M8 uses the shared index and never builds or parses its own ----------------


def test_a_scan_builds_one_index_and_static_parses_nothing(
    user_client, inline_real, db, monkeypatch
):
    built = []
    real_build = scan_workflow.build_index

    def counting_build(root, files, **kwargs):
        index = real_build(root, files, **kwargs)
        built.append(index)

        def no_parse(*args, **kwargs):  # any parse after indexing would be M8's own
            raise AssertionError("STATIC parsed source itself instead of using the M5 index")

        parse_guard.setattr(ast, "parse", no_parse)
        return index

    monkeypatch.setattr(scan_workflow, "build_index", counting_build)
    project_id, _ = upload_project(user_client, {"app/a.py": EVAL, "app/b.py": CLEAN})
    parse_guard = pytest.MonkeyPatch()
    try:
        result = scan(user_client, project_id, ["STATIC"])
    finally:
        parse_guard.undo()
    assert result["status"] == "COMPLETED", result
    assert len(built) == 1
    assert {f.rule_id for f in findings(db)} == {"CA-SEC-001"}


def test_static_reads_trees_modules_imports_symbols_and_paths_from_the_index(tmp_path):
    """With every file deleted after indexing, the AST rules and CA-BUG-009 still work from
    the index alone: trees, module names, imports, top-level symbols and path mappings."""
    write(
        tmp_path,
        {
            "pkg/__init__.py": "",
            "pkg/helpers.py": "def fmt(v):\n    return str(v)\n",
            "pkg/use.py": "from pkg.helpers import fmt, gone\n\n\ndef run(x):\n"
            "    return eval(x), fmt\n",
        },
    )
    ctx = context(tmp_path, architecture={}, targets=["pkg/use.py"])
    for path in tmp_path.rglob("*.py"):
        path.unlink()
    # The tools read files, so each is given its valid "nothing found" output here:
    # everything found below comes from the index alone.
    clean = {
        "bandit": '{"errors": [], "results": []}',
        "detect_secrets": '{"results": {}}',
        "pylint": "[]",
    }
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(static, "run_module", lambda module, *a, **k: clean.get(module, ""))
        result = static.StaticAnalyser().run(ctx)
    got = {(f.rule_id, f.line_start, f.evidence["sources"][0]) for f in result.findings}
    assert got == {("CA-SEC-001", 5, "ast"), ("CA-BUG-009", 1, "index")}
    assert result.covered_files == ["pkg/use.py"]
    assert ctx.index.by_path["pkg/use.py"].name == "pkg.use"


# 2. Full and diff-aware scans ------------------------------------------------------------


def test_full_scan_analyses_every_eligible_python_file_and_runs_no_code(
    user_client, inline_real, db, tmp_path
):
    marker = tmp_path / "ran.txt"
    files = {
        "app/a.py": EVAL,
        "app/b.py": CLEAN,
        "app/boom.py": marker_module(marker),
        "README.md": b"eval(x)\n",
        "venv/lib/site.py": EVAL,  # excluded by default
    }
    project_id, _ = upload_project(user_client, files)
    result = scan(user_client, project_id, ["STATIC"])
    assert result["status"] == "COMPLETED", result
    assert coverage(db, "STATIC") == {
        "app/a.py": "ANALYSED",
        "app/b.py": "ANALYSED",
        "app/boom.py": "ANALYSED",
    }
    assert {(f.rule_id, f.file_path) for f in findings(db)} == {("CA-SEC-001", "app/a.py")}
    assert not marker.exists()


@pytest.fixture
def context_pr(monkeypatch):
    """Head revision of the PR: a.py (changed, eval), c.py (changed, imports from the
    unchanged helpers.py), helpers.py (unchanged, has eval) and broken.py (unchanged,
    unparsable)."""
    head = "b" * 40
    monkeypatch.setitem(
        FILES[head],
        "app/c.py",
        b"from app.helpers import fmt\nfrom app.helpers import gone\n\nVALUE = fmt, gone\n",
    )
    monkeypatch.setitem(FILES[head], "app/helpers.py", b"def fmt(v):\n    return eval(v)\n")
    monkeypatch.setitem(FILES[head], "app/broken.py", BROKEN)


def test_diff_aware_scan_analyses_changed_files_against_the_whole_repository_index(
    user_client,
    repo_gh,  # noqa: F811
    inline_real,
    context_pr,
    db,
):
    project_id = github_project(user_client)
    response = start(user_client, project_id, diff_mode="PULL_REQUEST", pr_number=42)
    assert response.status_code == 201, response.text
    result = user_client.get(f"/api/projects/{project_id}/scans/1").json()
    assert result["status"] == "COMPLETED_WITH_WARNINGS", result  # broken.py
    assert result["changed_file_count"] == 2
    # Only the changed Python files are targets and covered; broken.py keeps its M5 status.
    assert coverage(db, "STATIC") == {
        "app/a.py": "ANALYSED",
        "app/c.py": "ANALYSED",
        "app/broken.py": "PARSE_FAILED",
    }
    got = {(f.rule_id, f.file_path, f.line_start) for f in findings(db)}
    # c.py's imports resolve against the unchanged helpers.py in the index: fmt exists,
    # gone does not. helpers.py's own eval is not reported, because it did not change.
    assert got == {("CA-SEC-001", "app/a.py", 2), ("CA-BUG-009", "app/c.py", 2)}


# 3. Parse failures -------------------------------------------------------------------------


def test_unparsable_target_is_never_covered_by_static(tmp_path):
    write(tmp_path, {"good.py": EVAL.decode(), "bad.py": BROKEN.decode()})
    ctx = context(tmp_path, architecture={})
    assert set(ctx.target_files) == {"good.py", "bad.py"}
    assert [f.path for f in ctx.index.parse_failures] == ["bad.py"]
    result = static.StaticAnalyser().run(ctx)
    assert result.covered_files == ["good.py"]
    assert {f.file_path for f in result.findings} == {"good.py"}


def test_partial_parse_failure_keeps_the_m5_status_and_analyses_the_rest(
    user_client, inline_real, db
):
    """ATC-96."""
    project_id, _ = upload_project(user_client, {"app/a.py": EVAL, "app/bad.py": BROKEN})
    result = scan(user_client, project_id, ["STATIC", "SE_STANDARDS"])
    assert result["status"] == "COMPLETED_WITH_WARNINGS", result
    assert [w["type"] for w in result["warnings"]] == ["PARSE_FAILED"]
    for analyser in ("STATIC", "SE_STANDARDS"):
        assert coverage(db, analyser) == {"app/a.py": "ANALYSED", "app/bad.py": "PARSE_FAILED"}
    assert not [f for f in findings(db) if f.file_path == "app/bad.py"]


def test_no_parsable_python_file_fails_the_scan(user_client, inline_real, db):
    project_id, _ = upload_project(user_client, {"app/a.py": BROKEN, "app/b.py": BROKEN})
    result = scan(user_client, project_id, ["STATIC"])
    assert result["status"] == "FAILED", result
    assert result["failure_reason"] == "No Python file could be parsed."
    assert [w["type"] for w in result["warnings"]] == ["PARSE_FAILED", "PARSE_FAILED"]
    assert runs(result)["STATIC"]["status"] != "DONE"
    assert "ANALYSED" not in coverage_all(db).values()
    assert findings(db) == []


def test_parse_warning_has_line_and_category(user_client, inline_real, db):
    project_id, _ = upload_project(user_client, {"app/a.py": EVAL, "app/bad.py": BROKEN})
    result = scan(user_client, project_id, ["STATIC"])
    assert result["status"] == "COMPLETED_WITH_WARNINGS", result
    assert result["warnings"] == [
        {
            "type": "PARSE_FAILED",
            "file": "app/bad.py",
            "message": "app/bad.py could not be parsed (syntax error at line 1).",
            "line": 1,
            "category": "syntax",
        }
    ]


def test_failed_scan_keeps_earlier_statuses(user_client, inline_real, db):
    files = {"app/a.py": EVAL, "app/b.py": EVAL}
    project_id, repo_id = upload_project(user_client, files)
    first = scan(user_client, project_id, ["STATIC"])
    assert first["status"] == "COMPLETED", first
    rows = findings(db)
    assert {r.file_path for r in rows} == {"app/a.py", "app/b.py"}
    assert {r.status for r in rows} == {"OPEN"}
    rows[0].status = "IGNORED"
    db.commit()
    before = {r.id: (r.status, r.fixed_in_scan_id) for r in findings(db)}

    new_version(user_client, repo_id, {"app/a.py": BROKEN, "app/b.py": BROKEN})
    second = scan(user_client, project_id, ["STATIC"])
    assert second["status"] == "FAILED", second
    assert second["failure_reason"] == "No Python file could be parsed."
    assert {r.id: (r.status, r.fixed_in_scan_id) for r in findings(db)} == before


def coverage_all(db) -> dict:
    from app.persistence.database.models.scan import ScanAnalyserCoverage

    db.expire_all()
    rows = db.scalars(select(ScanAnalyserCoverage)).all()
    return {(r.analyser, r.file_path): r.coverage_status for r in rows}


# 4. Analyser failure -----------------------------------------------------------------------


def unreadable(monkeypatch, tool: str) -> None:
    real = static.run_module

    def fake_run(module, *args, **kwargs):
        return "{not json" if module == tool else real(module, *args, **kwargs)

    monkeypatch.setattr(static, "run_module", fake_run)


def test_static_failure_is_controlled_and_other_analysers_finish(
    user_client, inline_real, db, monkeypatch
):
    unreadable(monkeypatch, "pylint")
    project_id, _ = upload_project(user_client, {"app/a.py": EVAL})
    result = scan(user_client, project_id, ["STATIC", "ARCHITECTURE", "SE_STANDARDS"])
    assert result["status"] == "COMPLETED_WITH_WARNINGS", result
    by = runs(result)
    assert by["STATIC"]["status"] == "FAILED"
    assert by["STATIC"]["error_message"] == "pylint returned output CodeAudit could not read"
    assert by["ARCHITECTURE"]["status"] == "DONE" and by["SE_STANDARDS"]["status"] == "DONE"
    assert coverage(db, "SE_STANDARDS") == {"app/a.py": "ANALYSED"}
    assert ("STATIC", "app/a.py") not in coverage_all(db)  # no coverage for the failed run
    assert not [f for f in findings(db) if "STATIC" in f.analysers]  # no partial result


def test_static_raises_a_tool_error_for_unreadable_output(tmp_path):
    write(tmp_path, {"m.py": EVAL.decode()})
    for tool in ("bandit", "detect_secrets", "pylint", "mypy"):
        with pytest.MonkeyPatch.context() as mp:
            unreadable(mp, tool)
            with pytest.raises(ToolError, match="returned output CodeAudit could not read"):
                static.StaticAnalyser().run(context(tmp_path, architecture={}))


def test_findings_stay_open_after_a_failed_run_and_are_fixed_only_after_valid_coverage(
    user_client, inline_real, db
):
    project_id, repo_id = upload_project(user_client, {"app/a.py": EVAL})
    scan(user_client, project_id, ["STATIC"])
    (finding,) = findings(db)
    assert finding.status == "OPEN"

    new_version(user_client, repo_id, {"app/a.py": CLEAN})
    with pytest.MonkeyPatch.context() as mp:
        unreadable(mp, "bandit")
        failed = scan(user_client, project_id, ["STATIC"])
    assert failed["status"] == "FAILED"  # the only selected analyser failed
    assert failed["failure_reason"] == "Every selected analyser failed."
    assert [f.status for f in findings(db)] == ["OPEN"]

    fixed = scan(user_client, project_id, ["STATIC"])
    assert fixed["status"] == "COMPLETED", fixed
    (row,) = findings(db)
    assert row.status == "FIXED"
    assert row.fixed_in_scan_id is not None
    assert coverage(db, "STATIC") == {"app/a.py": "ANALYSED"}


# 5. M4 fix validation ----------------------------------------------------------------------


def test_fix_validation_calls_static_without_a_scan_record_or_running_code(tmp_path):
    marker = tmp_path / "ran.txt"
    root = tmp_path / "patched"
    write(
        root,
        {
            "app/a.py": 'DB_PASSWORD = "S3cretPass99"\n\n\ndef run(x, cache={}):\n'
            "    return eval(x), DB_PASSWORD\n",
            "app/boom.py": marker_module(marker).decode(),
        },
    )
    index = index_module.build_index(root, ["app/a.py", "app/boom.py"])
    # An unsaved Scan entity: only its recorded settings are read, no database row exists.
    scan_record = ScanEntity(
        selected_analysers=["STATIC"],
        config_snapshot={
            "rule_settings": {"CA-REL-004": {"enabled": False}},
            "thresholds": {},
            "architecture": {},
        },
    )
    assert scan_record.id is None
    found = fix_validation._analyse(root, index, ["app/a.py"], scan_record)
    rules = {n.rule_id for n in found}
    assert rules == {"CA-SEC-001", "CA-SEC-004"}  # CA-REL-004 is disabled for this scan
    assert all(n.analysers == ["STATIC"] and n.fingerprint for n in found)
    assert "S3cretPass99" not in repr([(n.message, n.evidence) for n in found])
    assert not marker.exists()


@pytest.mark.parametrize("enabled", [True, False])
def test_fix_validation_uses_the_real_static_analyser_and_the_scan_rule_settings(
    user_client,
    fake,  # noqa: F811
    inline_real,
    fix_inline,  # noqa: F811
    validate_inline,
    db,
    enabled,
):
    add_key(user_client)
    project_id, _ = upload_project(user_client, {"app/a.py": EVAL})
    response = user_client.put(
        f"/api/projects/{project_id}/settings/rules",
        json={
            "enabled_analysers": ["STATIC"],
            "rule_settings": {"CA-REL-004": {"enabled": enabled}},
        },
    )
    assert response.status_code == 200, response.text
    scan(user_client, project_id, ["STATIC"])
    (item,) = user_client.get(f"/api/projects/{project_id}/findings").json()["items"]
    assert item["rule_id"] == "CA-SEC-001"
    # The fix removes eval but adds a mutable default (CA-REL-004).
    fake["GEMINI"].replies = [answer("def run(x, cache={}):\n    return int(x)")]
    response = user_client.post(
        f"/api/projects/{project_id}/fixes", json={"finding_ids": [item["id"]]}
    )
    assert response.status_code == 202, response.text
    (card,) = user_client.get(f"/api/projects/{project_id}/fixes").json()["items"]
    assert validate(user_client, project_id, [card["id"]]).status_code == 202
    v = latest(user_client, project_id)["validation"]
    assert v["status"] == "COMPLETED", v
    (verdict,) = v["fixes"]
    assert verdict["target_resolved"]
    if enabled:
        assert verdict["verdict"] == "VALIDATION_FAILED"
        assert [f["rule_id"] for f in verdict["new_findings"]] == ["CA-REL-004"]
    else:
        assert verdict["verdict"] == "PASSED" and verdict["new_findings"] == []


# 6. M13 boundary ---------------------------------------------------------------------------


def test_static_returns_raw_findings_and_leaves_identity_severity_and_status_to_m13(tmp_path):
    write(tmp_path, {"m.py": "import hashlib\n\n\ndef f(a):\n    return eval(a), hashlib.md5(a)\n"})
    result = static.StaticAnalyser().run(context(tmp_path, architecture={}))
    assert all(type(f) is RawFinding for f in result.findings)
    for f in result.findings:
        # No severity, confidence, fingerprint or status: M13 assigns those.
        assert f.default_severity is None and f.confidence is None
        assert not {"severity", "fingerprint", "status"} & set(f.evidence)
    # One occurrence found by two sources keeps both; two rules on one line stay apart.
    by_rule = {f.rule_id: f for f in result.findings}
    assert set(by_rule) == {"CA-SEC-001", "CA-SEC-006"}
    assert by_rule["CA-SEC-001"].evidence["sources"] == ["ast", "bandit:B307"]
    assert by_rule["CA-SEC-006"].evidence["sources"] == ["ast", "bandit:B324"]


def test_severity_override_and_fingerprint_come_from_m13(user_client, inline_real, db):
    project_id, _ = upload_project(user_client, {"app/a.py": EVAL})
    response = user_client.put(
        f"/api/projects/{project_id}/settings/rules",
        json={
            "enabled_analysers": ["STATIC"],
            "rule_settings": {"CA-SEC-001": {"enabled": True, "severity_override": "LOW"}},
        },
    )
    assert response.status_code == 200, response.text
    scan(user_client, project_id, ["STATIC"])
    (row,) = findings(db)
    assert row.severity == "LOW" and row.fingerprint
    assert db.scalars(select(Finding)).all() == [row]


def test_m8_and_m12_never_store_two_findings_for_one_defect(user_client, inline_real, db):
    code = (
        b'"""Cart."""\n\n\ndef add(item, items=[]):\n    """Add."""\n'
        b"    try:\n        items.append(item)\n    except:\n        pass\n    return items\n"
    )
    project_id, _ = upload_project(user_client, {"app/cart.py": code})
    result = scan(user_client, project_id, ["STATIC", "SE_STANDARDS"])
    assert {r: v["status"] for r, v in runs(result).items()} == {
        "STATIC": "DONE",
        "SE_STANDARDS": "DONE",
    }
    rows = findings(db)
    static_rows = {(f.rule_id, f.line_start) for f in rows if f.analysers == ["STATIC"]}
    assert static_rows == {("CA-REL-004", 4), ("CA-REL-001", 8), ("CA-REL-002", 8)}
    # Whatever M12 reports, none of it is on a line M8 already reported for the same defect.
    se_on_static_lines = [
        (f.rule_id, f.message)
        for f in rows
        if f.analysers == ["SE_STANDARDS"] and f.line_start in {4, 8}
        for word in ("mutable", "default", "except", "swallow")
        if word in f.message.lower()
    ]
    assert se_on_static_lines == []
    assert all(len(f.analysers) == 1 for f in rows)


def test_static_run_records_are_kept_by_m7(user_client, inline_real, db):
    project_id, _ = upload_project(user_client, {"app/a.py": EVAL})
    scan(user_client, project_id, ["STATIC"])
    db.expire_all()
    (run,) = db.scalars(select(AnalyserRun)).all()
    assert (run.analyser, run.status) == ("STATIC", "DONE")


def test_analysis_context_needs_no_scan():
    fields = AnalysisContext.__dataclass_fields__
    assert "scan_id" not in fields and "uow" not in fields
    assert fields["deadline"].default is None
