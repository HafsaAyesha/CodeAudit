"""Files a tool reports it could not analyse are never counted as analysed (PR 38 review).

Bandit 1.9.4 lists such files under "errors" (a syntax error from its own parser, a file it
cannot read, or an exception in one of its checks) and still exits 0, or 1 if another file
had issues. Pylint reports them as E0001 syntax-error (or F0001, F0002, F0010) with an
accepted exit code. Before the fix such a file was still covered, so a finding only that
tool reports was marked Fixed on unchanged code.

The real tools are made to fail with a coding cookie naming an unknown codec. Since M5
Phase 3 (17 Dec 2026) Module 5 decodes files the way Python does, so it rejects that cookie
too ("cannot be decoded"). To keep the case "Module 5 parsed the file but a tool could
not", the tests let Module 5 index the file with a valid cookie and then put the unknown
cookie back before the tools run (``tool_only_cookie``).

Policy: such a file is left out of STATIC's covered files, so Module 7 records it SKIPPED
(the existing coverage status for "the analyser did not cover this file") and Module 13
never marks its findings Fixed. Other files, and other tools' findings, are unaffected. The
tool's reason is never stored or shown.
"""

import json

import pytest

from app.business.services.analysis.analysers import static
from app.business.workflows import scan as scan_workflow
from app.persistence.static_tools.runner import ToolError
from tests.integration.static_analysis.test_static_pipeline import coverage
from tests.outside_scope.integration.test_scans import (
    findings,
    inline_real,
    new_version,
    scan,
    upload_project,
)
from tests.support.analysers import context, write

assert inline_real  # fixture used by name

COOKIE = b"# -*- coding: foobar -*-\n"
SHELVE = b"import shelve\n\n\ndef load(p):\n    return shelve.open(p)\n"  # Bandit B301 only
UNDEFINED = b"def total(items):\n    return sum(items) + missing_offset\n"  # Pylint only


def analyse(root, **kwargs):
    return static.StaticAnalyser().run(context(root, architecture={}, **kwargs))


GOOD_COOKIE = b"# -*- coding: utf-8 -*-\n"  # one line, like COOKIE; Module 5 accepts it


def _swap_cookies(root, rels, cookie_from: bytes, cookie_to: bytes) -> None:
    for rel in rels:
        path = root / rel
        raw = path.read_bytes()
        if raw.startswith(cookie_from):
            path.write_bytes(cookie_to + raw[len(cookie_from) :])


def analyse_tool_only_cookie(root, **kwargs):
    """Module 5 indexes the files with a valid cookie; the tools then see the unknown one."""
    rels = [p.relative_to(root).as_posix() for p in root.rglob("*.py")]
    _swap_cookies(root, rels, COOKIE, GOOD_COOKIE)
    ctx = context(root, architecture={}, **kwargs)
    _swap_cookies(root, rels, GOOD_COOKIE, COOKIE)
    return static.StaticAnalyser().run(ctx)


@pytest.fixture
def tool_only_cookie(monkeypatch):
    """The same for a whole scan: wraps the INDEXING step of the scan workflow."""
    real = scan_workflow.build_index

    def build(root, rel_paths, *args, **kwargs):
        _swap_cookies(root, rel_paths, COOKIE, GOOD_COOKIE)
        try:
            return real(root, rel_paths, *args, **kwargs)
        finally:
            _swap_cookies(root, rel_paths, GOOD_COOKIE, COOKIE)

    monkeypatch.setattr(scan_workflow, "build_index", build)


def bandit_output(mp, report: dict) -> None:
    real = static.run_module

    def fake(module, *args, **kwargs):
        return json.dumps(report) if module == "bandit" else real(module, *args, **kwargs)

    mp.setattr(static, "run_module", fake)


# Real tools ---------------------------------------------------------------------------------


def test_module5_and_the_tools_agree_on_an_unknown_coding_cookie(tmp_path):
    """M5 Phase 3: Module 5 now rejects the cookie too, as a decoding failure (FR11.3)."""
    write(tmp_path, {"bad.py": (COOKIE + SHELVE).decode()})
    ctx = context(tmp_path, architecture={})
    assert "bad.py" not in ctx.index.trees
    assert [(f.path, f.message) for f in ctx.index.parse_failures] == [
        ("bad.py", "cannot be decoded (unknown encoding)")
    ]


def test_module5_parses_the_file_that_bandit_and_pylint_cannot(tmp_path):
    write(tmp_path, {"bad.py": (COOKIE + SHELVE).decode()})
    _swap_cookies(tmp_path, ["bad.py"], COOKIE, GOOD_COOKIE)
    ctx = context(tmp_path, architecture={})
    _swap_cookies(tmp_path, ["bad.py"], GOOD_COOKIE, COOKIE)
    assert "bad.py" in ctx.index.trees and not ctx.index.parse_failures
    assert (tmp_path / "bad.py").read_bytes().startswith(COOKIE)  # what the tools will read


def test_bandit_error_alone_exit_0_leaves_the_file_uncovered(tmp_path):
    write(tmp_path, {"bad.py": (COOKIE + SHELVE).decode()})
    settings = {r: {"enabled": False} for r in static.PYLINT_RULES.values()}
    result = analyse_tool_only_cookie(tmp_path, rule_settings=settings)
    assert result.covered_files == []
    assert not [f for f in result.findings if f.rule_id == "CA-SEC-005"]


def test_bandit_error_with_findings_elsewhere_exit_1_keeps_those_findings(tmp_path):
    write(tmp_path, {"bad.py": (COOKIE + SHELVE).decode(), "good.py": SHELVE.decode()})
    result = analyse_tool_only_cookie(tmp_path)
    assert result.covered_files == ["good.py"]
    assert {(f.rule_id, f.file_path) for f in result.findings} >= {("CA-SEC-005", "good.py")}


def test_pylint_syntax_error_leaves_the_file_uncovered(tmp_path):
    write(tmp_path, {"bad.py": (COOKIE + UNDEFINED).decode(), "good.py": UNDEFINED.decode()})
    settings = {r: {"enabled": False} for r in static.BANDIT_RULES.values()}
    result = analyse_tool_only_cookie(tmp_path, rule_settings=settings)
    assert result.covered_files == ["good.py"]
    assert {(f.rule_id, f.file_path) for f in result.findings} == {("CA-BUG-001", "good.py")}


def test_a_clean_file_with_an_empty_errors_list_is_covered(tmp_path):
    write(tmp_path, {"m.py": "def f(x):\n    return x\n"})
    result = analyse(tmp_path)
    assert result.covered_files == ["m.py"] and result.findings == []


# Bandit "errors" shapes ----------------------------------------------------------------------


def test_multiple_bandit_errors_leave_each_file_uncovered(tmp_path):
    write(tmp_path, {"a.py": "x = 1\n", "b.py": "y = 2\n", "c.py": "z = 3\n"})
    report = {
        "errors": [
            {"filename": "./a.py", "reason": "exception while scanning file"},
            {"filename": "b.py", "reason": "No such file or directory"},
        ],
        "results": [],
    }
    with pytest.MonkeyPatch.context() as mp:
        bandit_output(mp, report)
        result = analyse(tmp_path)
    assert result.covered_files == ["c.py"]


def test_findings_reported_alongside_an_error_for_the_same_file_are_kept(tmp_path):
    write(tmp_path, {"a.py": "import pickle\n\n\ndef f(b):\n    return pickle.loads(b)\n"})
    result_entry = {
        "test_id": "B301",
        "filename": "./a.py",
        "line_number": 5,
        "line_range": [5],
        "issue_text": "Pickle can be unsafe.",
    }
    report = {"errors": [{"filename": "./a.py", "reason": "x"}], "results": [result_entry]}
    with pytest.MonkeyPatch.context() as mp:
        bandit_output(mp, report)
        result = analyse(tmp_path)
    assert result.covered_files == []
    assert [(f.rule_id, f.line_start) for f in result.findings] == [("CA-SEC-005", 5)]


@pytest.mark.parametrize(
    "errors",
    [
        None,  # the field is missing: Bandit 1.9.4 always prints it
        {"filename": "a.py"},  # not a list
        ["a.py"],  # an entry that is not an object
        [{"reason": "x"}],  # an entry without a file
        [{"filename": 7}],
        [{"filename": "elsewhere.py", "reason": "x"}],  # a file Bandit was not given
    ],
)
def test_a_malformed_errors_list_raises_a_tool_error(tmp_path, errors):
    write(tmp_path, {"a.py": "x = 1\n"})
    report = {"results": []} if errors is None else {"errors": errors, "results": []}
    with pytest.MonkeyPatch.context() as mp:
        bandit_output(mp, report)
        with pytest.raises(ToolError, match="bandit returned output CodeAudit could not read"):
            analyse(tmp_path)


def test_the_tools_reason_is_never_stored(tmp_path):
    secret = "S3cretPass99"
    write(tmp_path, {"a.py": f'DB_PASSWORD = "{secret}"\n', "b.py": "x = 1\n"})
    report = {"errors": [{"filename": "./a.py", "reason": f"near {secret}"}], "results": []}
    with pytest.MonkeyPatch.context() as mp:
        bandit_output(mp, report)
        result = analyse(tmp_path)
    assert result.covered_files == ["b.py"]
    assert secret not in repr(result)


@pytest.mark.parametrize("code", ["E0001", "F0001", "F0002", "F0010"])
def test_each_pylint_could_not_analyse_message_leaves_the_file_uncovered(tmp_path, code):
    write(tmp_path, {"a.py": "x = 1\n", "b.py": "y = 2\n"})
    message = {
        "message-id": code,
        "symbol": "x",
        "path": "a.py",
        "line": 1,
        "message": "near S3cretPass99",
    }
    real = static.run_module

    def fake(module, *args, **kwargs):
        return json.dumps([message]) if module == "pylint" else real(module, *args, **kwargs)

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(static, "run_module", fake)
        result = analyse(tmp_path)
    assert result.covered_files == ["b.py"]
    assert "S3cretPass99" not in repr(result)


# Scan pipeline: unchanged code, a finding only the failing tool reports ----------------------


@pytest.mark.parametrize(("code", "rule"), [(SHELVE, "CA-SEC-005"), (UNDEFINED, "CA-BUG-001")])
def test_a_file_the_tool_could_not_analyse_never_marks_its_findings_fixed(
    user_client, inline_real, db, code, rule, tool_only_cookie
):
    project_id, repo_id = upload_project(user_client, {"app/a.py": code, "app/b.py": b"x = 1\n"})
    scan(user_client, project_id, ["STATIC"])
    assert [(f.rule_id, f.status) for f in findings(db)] == [(rule, "OPEN")]

    # The same code behind a coding cookie Module 5 accepts but the tool rejects.
    new_version(user_client, repo_id, {"app/a.py": COOKIE + code, "app/b.py": b"x = 1\n"})
    result = scan(user_client, project_id, ["STATIC"])
    assert result["status"] == "COMPLETED", result
    assert coverage(db, "STATIC") == {"app/a.py": "SKIPPED", "app/b.py": "ANALYSED"}
    assert [(f.rule_id, f.status) for f in findings(db)] == [(rule, "OPEN")]
    assert "foobar" not in json.dumps(result)


def test_unchanged_code_with_a_bandit_error_keeps_its_finding_open(
    user_client, inline_real, db, monkeypatch
):
    """ATC-55."""
    project_id, _ = upload_project(user_client, {"app/a.py": SHELVE, "app/b.py": b"x = 1\n"})
    scan(user_client, project_id, ["STATIC"])
    assert [(f.rule_id, f.status) for f in findings(db)] == [("CA-SEC-005", "OPEN")]
    report = {"errors": [{"filename": "./app/a.py", "reason": "x"}], "results": []}
    with pytest.MonkeyPatch.context() as mp:
        bandit_output(mp, report)
        scan(user_client, project_id, ["STATIC"])
    assert coverage(db, "STATIC") == {"app/a.py": "SKIPPED", "app/b.py": "ANALYSED"}
    assert [(f.rule_id, f.status) for f in findings(db)] == [("CA-SEC-005", "OPEN")]
