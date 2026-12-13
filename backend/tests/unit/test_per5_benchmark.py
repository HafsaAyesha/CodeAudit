"""Phase 11: the scan deadline inside STATIC and the PER-5 benchmark and acceptance mode."""

import ast
import json
import time

import pytest

from app.business.services.analysis.analysers import static
from app.business.services.analysis.base import AnalyserResult
from app.business.services.evaluation import static_eval
from app.persistence.static_tools import runner
from app.persistence.static_tools.runner import TOOL_TIMEOUT_SECONDS, ToolError
from pipeline import bench_static as bench
from tests.unit.test_analysers import CLEAN_TOOL_OUTPUT, context, write

# Scan deadline ------------------------------------------------------------------------------


class Clock:
    """A monotonic clock the test moves forward by hand."""

    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def test_a_tool_that_ends_past_the_deadline_stops_the_next_one(tmp_path, monkeypatch):
    write(tmp_path, {"m.py": "x = 1\n"})
    clock = Clock()
    monkeypatch.setattr(static.time, "monotonic", clock)
    started: list[str] = []

    def slow(module, args, cwd, ok_codes=(0, 1), timeout=TOOL_TIMEOUT_SECONDS, **_):
        started.append(module)
        clock.now += 61  # the first tool runs past the deadline
        return CLEAN_TOOL_OUTPUT[module]

    monkeypatch.setattr(static, "run_module", slow)
    ctx = context(tmp_path, architecture={})
    ctx.deadline = clock.now + 60
    with pytest.raises(ToolError, match="Scan deadline exceeded"):
        static.StaticAnalyser().run(ctx)
    assert started == ["bandit"]


def test_each_tool_gets_only_the_time_left(tmp_path, monkeypatch):
    write(tmp_path, {"m.py": "x = 1\n"})
    clock = Clock()
    monkeypatch.setattr(static.time, "monotonic", clock)
    given: list[tuple[str, int]] = []

    def tool(module, args, cwd, ok_codes=(0, 1), timeout=TOOL_TIMEOUT_SECONDS, **_):
        given.append((module, timeout))
        clock.now += 10
        return CLEAN_TOOL_OUTPUT[module]

    monkeypatch.setattr(static, "run_module", tool)
    ctx = context(tmp_path, architecture={})
    ctx.deadline = clock.now + 45
    static.StaticAnalyser().run(ctx)
    # 45 s left at the start, 10 s less after each tool; never more than the configured limit.
    assert given == [("bandit", 45), ("detect_secrets", 35), ("pylint", 25), ("mypy", 15)]

    given.clear()
    ctx.deadline = clock.now + TOOL_TIMEOUT_SECONDS * 10
    static.StaticAnalyser().run(ctx)
    assert [t for _, t in given] == [TOOL_TIMEOUT_SECONDS] * 4


def test_the_benchmark_uses_module_7s_scan_limit_as_its_deadline(monkeypatch):
    seen = []

    class Probe:
        id = "PROBE"

        def run(self, ctx):
            seen.append(ctx.deadline - time.monotonic())
            return AnalyserResult([], list(ctx.target_files))

    monkeypatch.setattr(static_eval.get_settings(), "scan_time_limit_seconds", 1800)
    result = static_eval.benchmark({"a.py": "x = 1\n"}, [Probe()])
    assert 1790 < seen[0] <= 1800
    assert result["configuration"]["scan_time_limit_seconds"] == 1800


# The generated repository -------------------------------------------------------------------


def test_benchmark_repository_has_exactly_300_python_files():
    files = bench.repository()
    assert len(files) == 300
    assert all(path.endswith(".py") for path in files)
    assert files == bench.repository()  # the same on every run
    for code in files.values():
        ast.parse(code)


def test_benchmark_repository_is_representative():
    files = bench.repository()
    modules = [c for p, c in files.items() if not p.endswith("__init__.py")]
    assert sum(p.endswith("__init__.py") for p in files) == bench.PACKAGES
    assert all("class Store" in c and "import json" in c for c in modules)
    assert 120 <= sum(c.count("\n") for c in modules) / len(modules) <= 180
    # every kind of seeded defect occurs, and most functions are clean
    for template in bench.DEFECTS:
        first = template.format(name="f").strip().splitlines()[1].strip()
        assert sum(first in c for c in modules) >= 10, first
    assert "from pkg0.mod0" in files["pkg8/mod2.py"]  # the seeded layer violation


# Acceptance mode -----------------------------------------------------------------------------


def good_run() -> dict:
    """A run that meets PER-5 on a machine that meets OE-6."""
    return {
        "files": 300,
        "seconds": {"index": 1, "STATIC": 100, "ML": 200, "ARCHITECTURE": 1, "SE_STANDARDS": 50},
        "total_seconds": 352,
        "elapsed_seconds": 353,
        "skipped": {},
        "failures": {},
        "analysers": dict.fromkeys(bench.ALL_ANALYSERS, "operational"),
        "ml_model": {"installed": True, "loaded": True, "detail": None},
        "environment": {
            "declared_name": "OE-6 worker 1",
            "python": "3.12.3",
            "cpus_available": 2,
            "cpu_quota": None,
            "effective_memory_mb": 4096,
            "workspace_free_mb": 10240,
            "tools": {"bandit": "1.9.4", "detect-secrets": "1.5.0", "pylint": "4", "mypy": "2"},
        },
    }


def test_a_run_meeting_every_requirement_has_no_deviation():
    assert bench.deviations(good_run()) == []


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        ({"cpus_available": 1}, "1 CPUs available, OE-6 requires at least 2"),
        ({"cpus_available": 8, "cpu_quota": 1.5}, "1.5 CPUs available, OE-6 requires at least 2"),
        ({"effective_memory_mb": 2048}, "2048 MB memory, OE-6 requires at least 4096 MB"),
        ({"effective_memory_mb": None}, "None MB memory, OE-6 requires at least 4096 MB"),
        ({"workspace_free_mb": 5000}, "5000 MB free temporary storage, OE-6 requires 10240 MB"),
        ({"python": "3.13.1"}, "Python 3.13.1, the scan worker runs 3.12"),
        ({"declared_name": None}, "not declared as the OE-6 scan worker (--environment '')"),
        (
            {"declared_name": "laptop"},
            "not declared as the OE-6 scan worker (--environment 'laptop')",
        ),
    ],
)
def test_environment_deviations_are_detected(change, expected):
    run = good_run()
    run["environment"].update(change)
    assert bench.deviations(run) == [expected]


def test_missing_model_and_skipped_analyser_are_detected():
    run = good_run()
    run["skipped"] = {"ML": "No trained model is installed on this server."}
    run["analysers"] = bench.analyser_status(run)
    run["ml_model"] = {"installed": False, "loaded": False, "detail": run["skipped"]["ML"]}
    assert bench.deviations(run) == [
        "ML skipped: No trained model is installed on this server.",
        "ML model is not installed",
    ]


def test_a_skipped_analyser_is_never_operational():
    run = good_run()
    run["skipped"] = {"SE_STANDARDS": "pycodestyle is not installed"}
    del run["seconds"]["SE_STANDARDS"]
    status = bench.analyser_status(run)
    assert status["SE_STANDARDS"] == "skipped: pycodestyle is not installed"
    assert bench.deviations({**run, "analysers": status}) == [
        "SE_STANDARDS skipped: pycodestyle is not installed"
    ]


def test_failed_analysers_are_recorded_and_fail_acceptance(monkeypatch):
    class Broken:
        id = "ML"

        def run(self, ctx):
            raise MemoryError("model 'secret' too big")

    class Fine:
        id = "ARCHITECTURE"

        def run(self, ctx):
            return AnalyserResult([], list(ctx.target_files))

    result = static_eval.benchmark({"a.py": "x = 1\n"}, [Broken(), Fine()])
    assert result["failures"] == {"ML": "MemoryError: model '***' too big"}
    assert result["covered_files"] == {"ARCHITECTURE": 1}  # the others still ran

    run = good_run()
    run["failures"] = {"ML": "MemoryError: model '***' too big"}
    del run["seconds"]["ML"]
    run["analysers"] = bench.analyser_status(run)
    run["ml_model"]["loaded"] = False
    assert bench.deviations(run) == [
        "ML failed: MemoryError: model '***' too big",
        "ML model did not load and run",
    ]


def test_a_slow_scan_or_wrong_file_count_fails():
    run = good_run()
    run["elapsed_seconds"], run["files"] = 601, 299
    assert bench.deviations(run) == [
        "299 files instead of 300",
        "elapsed_seconds 601 s, over the 600 s limit",
    ]


def test_acceptance_exits_1_when_a_requirement_is_unmet(monkeypatch, tmp_path, capsys):
    run = good_run()
    run["environment"]["cpus_available"] = 1
    monkeypatch.setattr(bench, "run", lambda name: json.loads(json.dumps(run)))
    out = tmp_path / "per5.json"
    assert bench.main(["--acceptance", "--out", str(out)]) == 1
    saved = json.loads(out.read_text())
    assert saved["per5_met"] is False and saved["per5_status"] == "Not Met"
    assert saved["deviations"] == ["1 CPUs available, OE-6 requires at least 2"]


def test_a_valid_acceptance_result_is_recorded_accurately(monkeypatch, tmp_path, capsys):
    run = good_run()
    monkeypatch.setattr(bench, "run", lambda name: json.loads(json.dumps(run)))
    out = tmp_path / "per5.json"
    assert bench.main(["--acceptance", "--out", str(out)]) == 0
    saved = json.loads(out.read_text())
    assert saved == {
        **run,
        "mode": "acceptance",
        "deviations": [],
        "per5_met": True,
        "per5_status": "Met",
    }
    assert json.loads(capsys.readouterr().out) == saved  # printed and saved output agree


def test_a_development_run_never_claims_per5(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(bench, "run", lambda name: good_run())
    assert bench.main([]) == 0
    printed = json.loads(capsys.readouterr().out)
    assert printed["mode"] == "development" and "per5_met" not in printed
    assert printed["per5_status"].startswith("Not assessed")


def test_every_run_records_the_environment_and_configuration(monkeypatch):
    monkeypatch.setattr(bench, "repository", lambda: {"pkg0/a.py": "x = 1\n"})
    monkeypatch.setattr(bench, "ALL_ANALYSERS", ("ARCHITECTURE", "NOPE"))
    result = bench.run("dev box")
    assert result["environment"]["declared_name"] == "dev box"
    for key in (
        "python",
        "cpus_available",
        "cpu_quota",
        "effective_memory_mb",
        "workspace_free_mb",
        "tools",
        "hostname",
    ):
        assert key in result["environment"]
    assert result["configuration"]["analysers"] == ["ARCHITECTURE"]
    assert result["configuration"]["architecture"] == bench.ARCHITECTURE
    assert result["analysers"] == {"ARCHITECTURE": "operational", "NOPE": "skipped: not installed"}
    assert result["peak_memory_mb"]["supported"] is True
    assert result["files"] == 1 and "elapsed_seconds" in result


# System facts --------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("content", "expected"),
    [("200000 100000\n", 2.0), ("150000 100000", 1.5), ("max 100000", None), ("junk", None)],
)
def test_cpu_quota_is_read_from_the_cgroup(tmp_path, content, expected):
    path = tmp_path / "cpu.max"
    path.write_text(content)
    assert runner.cpu_quota(str(path)) == expected
    assert runner.cpu_quota(str(tmp_path / "missing")) is None


def test_physical_memory_is_read_from_meminfo(tmp_path):
    path = tmp_path / "meminfo"
    path.write_text("MemTotal:        4194304 kB\nMemFree: 1 kB\n")
    assert runner.physical_memory_mb(str(path)) == 4096
    assert runner.physical_memory_mb(str(tmp_path / "missing")) is None
