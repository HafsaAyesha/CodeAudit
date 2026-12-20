"""How STATIC treats each tool's output (Phase 10 review): valid, malformed, empty and a
non-zero exit, tested separately for every tool.

Bandit, detect-secrets and Pylint always print a JSON document, even when they find nothing
(`{"results": []...}`, `{"results": {}...}` and `[]`). Empty output, or a document without
the expected shape, means the tool did not run properly: STATIC fails with a ToolError that
quotes nothing, so its files are not covered and no old finding can be marked Fixed. mypy
prints nothing when it finds nothing, so its empty output is a clean result.
"""

import json
import os
import subprocess
import sys
from dataclasses import replace
from pathlib import Path

import pytest

from app.business.services.analysis.analysers import static
from app.business.services.analysis.index import build_index
from app.persistence.static_tools import runner
from app.persistence.static_tools.runner import ToolError
from tests.integration.static_analysis.test_static_pipeline import coverage
from tests.outside_scope.integration.test_scans import findings, inline_real, scan, upload_project
from tests.support.analysers import CLEAN_TOOL_OUTPUT, context, write

assert inline_real  # fixture used by name

SECRET = "S3cretPass99"
CODE = f'DB_PASSWORD = "{SECRET}"\n\n\ndef run(x):\n    return eval(x)\n'
TOOLS = ("bandit", "detect_secrets", "pylint", "mypy")


def with_output(mp, tool: str, output: str) -> None:
    real = static.run_module

    def fake(module, *args, **kwargs):
        return output if module == tool else real(module, *args, **kwargs)

    mp.setattr(static, "run_module", fake)


def analyse(root):
    return static.StaticAnalyser().run(context(root, architecture={}))


@pytest.fixture
def repo(tmp_path):
    return write(tmp_path, {"m.py": CODE})


@pytest.mark.parametrize("tool", TOOLS)
def test_valid_output_gives_findings_and_coverage(repo, tool):
    # The real tools, unchanged: the baseline the other cases are compared against.
    """ATC-52."""
    result = analyse(repo)
    assert result.covered_files == ["m.py"]
    assert {f.rule_id for f in result.findings} == {"CA-SEC-001", "CA-SEC-004"}


@pytest.mark.parametrize(
    "output",
    ["{not json", "[1, 2", "null", '"text"', f"Traceback: {SECRET}"],
)
@pytest.mark.parametrize("tool", ["bandit", "detect_secrets", "pylint"])
def test_malformed_output_raises_a_tool_error_that_quotes_nothing(repo, tool, output):
    with pytest.MonkeyPatch.context() as mp:
        with_output(mp, tool, output)
        with pytest.raises(ToolError) as raised:
            analyse(repo)
    assert str(raised.value).endswith("returned output CodeAudit could not read")
    assert SECRET not in str(raised.value) and output not in str(raised.value)


@pytest.mark.parametrize(
    ("tool", "output"),
    [
        ("bandit", "[]"),  # not a report
        ("bandit", '{"errors": []}'),  # a report without results
        (
            "bandit",
            '{"errors": [], "results": [{"test_id": "B307"}]}',
        ),  # a result without its fields
        ("detect_secrets", '{"version": "1.5.0"}'),
        ("detect_secrets", '{"results": []}'),
        ("pylint", "{}"),
        ("pylint", '[{"message-id": "E0602"}]'),
        ("mypy", '{"severity": "error", "code": "arg-type"}'),
    ],
)
def test_output_without_the_expected_shape_raises_a_tool_error(repo, tool, output):
    with pytest.MonkeyPatch.context() as mp:
        with_output(mp, tool, output)
        with pytest.raises(ToolError, match="returned output CodeAudit could not read"):
            analyse(repo)


@pytest.mark.parametrize("output", ["", "\n", "   "])
@pytest.mark.parametrize("tool", ["bandit", "detect_secrets", "pylint"])
def test_empty_output_raises_a_tool_error(repo, tool, output):
    """ATC-53."""
    with pytest.MonkeyPatch.context() as mp:
        with_output(mp, tool, output)
        with pytest.raises(ToolError, match="returned no output"):
            analyse(repo)


@pytest.mark.parametrize("output", ["", "\n"])
def test_empty_mypy_output_is_a_clean_result(repo, output):
    with pytest.MonkeyPatch.context() as mp:
        with_output(mp, "mypy", output)
        result = analyse(repo)
    assert result.covered_files == ["m.py"]
    assert {f.rule_id for f in result.findings} == {"CA-SEC-001", "CA-SEC-004"}


@pytest.mark.parametrize("tool", TOOLS)
def test_a_non_zero_exit_raises_a_tool_error_that_quotes_nothing(repo, tool):
    real = subprocess.run

    def exits_badly(cmd, *args, **kwargs):
        if cmd[cmd.index("-m") + 1] != runner.ENTRY_POINTS.get(tool, tool):
            return real(cmd, *args, **kwargs)
        return subprocess.CompletedProcess(
            cmd, 99, stdout=f"line 1: {SECRET}", stderr=f"ValueError: {SECRET}"
        )

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(runner.subprocess, "run", exits_badly)
        with pytest.raises(ToolError) as raised:
            analyse(repo)
    assert str(raised.value) == f"{tool} exited with code 99 (ValueError)"


# Code whose only finding comes from one tool, so that tool printing nothing would otherwise
# look like the defect had been removed.
ONLY_FROM = {
    "bandit": (b"import shelve\n\n\ndef load(p):\n    return shelve.open(p)\n", "CA-SEC-005"),
    "detect_secrets": (b"# AKIA" + b"IOSFODNN7EXAMPLE\nVALUE = 1\n", "CA-SEC-004"),
    "pylint": (b"def total(items):\n    return sum(items) + missing_offset\n", "CA-BUG-001"),
}


@pytest.mark.parametrize("tool", sorted(ONLY_FROM))
def test_empty_output_never_marks_old_findings_fixed(user_client, inline_real, db, tool):
    """A tool that printed nothing (for example, one that crashed with an accepted exit
    code) must not count as a clean run: the unchanged defect it alone reports stays Open."""
    code, rule = ONLY_FROM[tool]
    project_id, _ = upload_project(user_client, {"app/a.py": code})
    scan(user_client, project_id, ["STATIC", "SE_STANDARDS"])
    before = [(f.rule_id, f.status) for f in findings(db) if "STATIC" in f.analysers]
    assert before == [(rule, "OPEN")]

    with pytest.MonkeyPatch.context() as mp:
        with_output(mp, tool, "")
        result = scan(user_client, project_id, ["STATIC", "SE_STANDARDS"])
    runs = {r["analyser"]: r for r in result["analyser_runs"]}
    assert runs["STATIC"]["status"] == "FAILED"
    assert runs["STATIC"]["error_message"] == f"{tool.replace('_', '-')} returned no output"
    assert runs["SE_STANDARDS"]["status"] == "DONE"
    assert result["status"] == "COMPLETED_WITH_WARNINGS"
    assert coverage(db, "SE_STANDARDS") == {"app/a.py": "ANALYSED"}
    assert [(f.rule_id, f.status) for f in findings(db) if "STATIC" in f.analysers] == before


def test_a_mypy_crash_with_exit_1_and_no_output_fails_the_run(repo):
    """ATC-54: mypy exits 1 only when it prints errors, but any Python crash also exits 1 with
    nothing on stdout. That must not count as a clean result."""
    real = subprocess.run

    def crashes(cmd, *args, **kwargs):
        if cmd[cmd.index("-m") + 1] != "mypy":
            return real(cmd, *args, **kwargs)
        stderr = f"Traceback (most recent call last):\nImportError: near {SECRET}\n"
        return subprocess.CompletedProcess(cmd, 1, stdout="", stderr=stderr)

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(runner.subprocess, "run", crashes)
        with pytest.raises(ToolError) as raised:
            analyse(repo)
    assert str(raised.value) == "mypy exited with code 1 (ImportError) and printed nothing"


def test_mypy_exit_1_with_its_errors_is_a_valid_result(tmp_path):
    write(tmp_path, {"m.py": 'def f(x: int) -> int:\n    return x\n\n\nY = f("a")\n'})
    result = analyse(tmp_path)
    assert result.covered_files == ["m.py"]
    assert [f.rule_id for f in result.findings] == ["CA-BUG-005"]


def test_a_mypy_crash_never_marks_its_findings_fixed(user_client, inline_real, db):
    code = b'def f(x: int) -> int:\n    return x\n\n\nY = f("a")\n'
    project_id, _ = upload_project(user_client, {"app/a.py": code})
    scan(user_client, project_id, ["STATIC"])
    assert [(f.rule_id, f.status) for f in findings(db)] == [("CA-BUG-005", "OPEN")]
    real = subprocess.run

    def crashes(cmd, *args, **kwargs):
        if cmd[cmd.index("-m") + 1] != "mypy":
            return real(cmd, *args, **kwargs)
        return subprocess.CompletedProcess(cmd, 1, stdout="", stderr="ImportError: x\n")

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(runner.subprocess, "run", crashes)
        result = scan(user_client, project_id, ["STATIC"])
    assert result["status"] == "FAILED"
    assert result["analyser_runs"][0]["error_message"] == (
        "mypy exited with code 1 (ImportError) and printed nothing"
    )
    assert [(f.rule_id, f.status) for f in findings(db)] == [("CA-BUG-005", "OPEN")]


def test_static_tools_receive_only_target_files(tmp_path, monkeypatch):
    """M5 Phase 2 (FR5.20): every tool gets explicit target paths, never the root folder or
    an excluded file, even when excluded files sit in the snapshot next to the targets."""
    root = write(
        tmp_path,
        {"app/a.py": CODE, "app/b.py": "X = 1\n", "legacy/old.py": CODE, "venv/v.py": CODE},
    )
    targets = ["app/a.py", "app/b.py"]  # what M7 left after the exclusions
    ctx = context(root, architecture={})
    ctx = replace(ctx, index=build_index(root, targets), target_files=tuple(targets))
    calls: list[tuple[str, list[str]]] = []

    def fake(module, args, cwd, **kwargs):
        assert cwd == root
        calls.append((module, list(args)))
        return CLEAN_TOOL_OUTPUT[module]

    monkeypatch.setattr(static, "run_module", fake)
    result = static.StaticAnalyser().run(ctx)

    assert {module for module, _ in calls} == set(TOOLS)
    for module, args in calls:
        files = [a for a in args if a.endswith(".py")]
        assert files == targets, module
        for a in args:
            assert a not in (".", "./", str(root), "app", "legacy", "venv"), (module, a)
            assert "legacy" not in a and "venv" not in a, (module, a)
    assert sorted(result.covered_files) == targets


# ------------------------------------------------- hosts without a multiprocessing Pool, and
# repositories mypy refuses to check as a whole


def test_detect_secrets_scans_many_files_without_a_process_pool(tmp_path):
    # detect-secrets scans several files through multiprocessing.Pool, which fails with
    # FileNotFoundError where there is no /dev/shm (Vercel). Its stand-in never starts one.
    write(tmp_path, {"a.py": "X = 1\n", "b.py": 'KEY = "AKIA' + 'IOSFODNN7EXAMPLE"\n'})
    script = (
        "import multiprocessing, runpy, sys\n"
        "def no_pool(*a, **k): raise FileNotFoundError(2, 'No such file or directory')\n"
        "multiprocessing.Pool = no_pool\n"
        "import multiprocessing.pool\n"
        "multiprocessing.pool.Pool = no_pool\n"
        "sys.argv = ['detect-secrets', 'scan', '--no-verify', 'a.py', 'b.py']\n"
        f"runpy.run_module({runner.ENTRY_POINTS['detect_secrets']!r}, run_name='__main__')\n"
    )
    proc = subprocess.run(
        [sys.executable, "-c", script],
        cwd=tmp_path,
        env={**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[3])},
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr[-300:]
    assert set(json.loads(proc.stdout)["results"]) == {"b.py"}


def test_a_folder_mypy_refuses_leaves_only_its_files_unanalysed(tmp_path):
    # "my-pkg" holds __init__.py but is not a valid package name: mypy stops with exit code 2
    # for any run that includes its files. Those files are not covered; the others are checked.
    bad_return = "def f(x: int) -> str:\n    return x\n"
    write(tmp_path, {"my-pkg/__init__.py": "", "my-pkg/a.py": bad_return, "ok/b.py": bad_return})
    result = analyse(tmp_path)
    assert {f.file_path for f in result.findings if f.rule_id == "CA-BUG-005"} == {"ok/b.py"}
    assert "ok/b.py" in result.covered_files
    assert "my-pkg/a.py" not in result.covered_files
    assert "my-pkg/__init__.py" not in result.covered_files
