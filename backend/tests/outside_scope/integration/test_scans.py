"""Scan pipeline: index, exclusions, aggregation statuses, orchestrator and the scan API.

Module 7, outside the 30% scope. The Module 5 tests that were in this file moved to
tests/unit/repository_parser/test_index_basics.py and
tests/integration/repository_parser/test_indexing_in_scans.py; the fixtures and helpers stay
here because many test modules import them.
"""

from pathlib import Path

import networkx as nx
import pytest
from sqlalchemy import select

from app.business.rules import registry
from app.business.services.analysis.base import (
    Analyser,
    AnalyserResult,
    AnalysisContext,
    RawFinding,
    anchor_for,
)
from app.business.services.scans import scans as scan_service
from app.business.transactions import new_unit_of_work
from app.business.workflows import scan as scan_workflow
from app.business.workflows.scan import run_scan
from app.persistence.database.models import Finding, Project, Scan
from app.persistence.database.models.scan import ScanAnalyserCoverage
from tests.conftest import login, register
from tests.functional.repository_integration.test_local_repositories import zip_bytes

# ------------------------------------------------------------------ fake analysers


class FakeStatic(Analyser):
    """Reports CA-SEC-001 on every line that calls eval()."""

    id = "STATIC"

    def run(self, ctx: AnalysisContext) -> AnalyserResult:
        findings = []
        for path in ctx.target_files:
            for no, text in enumerate(ctx.index.sources[path].splitlines(), start=1):
                if "eval(" in text:
                    findings.append(
                        RawFinding(
                            rule_id="CA-SEC-001",
                            file_path=path,
                            line_start=no,
                            line_end=no,
                            message="Use of eval()",
                            anchor=anchor_for(ctx, path, no),
                            evidence={"snippet": ctx.snippet(path, no, no)},
                        )
                    )
        return AnalyserResult(findings, list(ctx.target_files))


class FakeSE(Analyser):
    """Reports CA-SE-001 for modules longer than max_module_lines."""

    id = "SE_STANDARDS"

    def run(self, ctx: AnalysisContext) -> AnalyserResult:
        limit = ctx.thresholds["max_module_lines"]
        findings = [
            RawFinding(
                rule_id="CA-SE-001",
                file_path=p,
                line_start=1,
                line_end=None,
                message="Module too long",
                anchor="module",
            )
            for p in ctx.target_files
            if len(ctx.index.sources[p].splitlines()) > limit
        ]
        return AnalyserResult(findings, list(ctx.target_files))


class Broken(Analyser):
    id = "ARCHITECTURE"

    def run(self, ctx: AnalysisContext) -> AnalyserResult:
        raise RuntimeError("boom")


@pytest.fixture
def analysers(monkeypatch):
    saved = dict(registry._ANALYSERS)
    registry._ANALYSERS.clear()
    for a in (FakeStatic(), FakeSE(), Broken()):
        registry.register(a)
    yield
    registry._ANALYSERS.clear()
    registry._ANALYSERS.update(saved)


@pytest.fixture
def inline(monkeypatch, analysers):
    """Run queued scans straight away in a separate session, like the worker would."""

    def run(scan_id: int) -> None:
        session = new_unit_of_work()
        try:
            run_scan(session, scan_id)
        finally:
            session.close()

    monkeypatch.setattr(scan_service, "_enqueue", run)


@pytest.fixture
def queued(monkeypatch, analysers):
    """Leave scans queued, as if no worker had picked them up yet."""
    monkeypatch.setattr(scan_service, "_enqueue", lambda scan_id: None)


# ------------------------------------------------------------------ helpers


def upload_project(client, files: dict[str, bytes]) -> tuple[int, int]:
    response = client.post(
        "/api/local-repositories",
        data={"name": "legacy-billing"},
        files={"file": ("r.zip", zip_bytes(files), "application/zip")},
    )
    assert response.status_code == 201, response.text
    repo_id = response.json()["id"]
    response = client.post(
        "/api/projects",
        json={"name": "inventory-api", "source_type": "LOCAL", "local_repository_id": repo_id},
    )
    assert response.status_code == 201, response.text
    return response.json()["id"], repo_id


def new_version(client, repo_id: int, files: dict[str, bytes]) -> None:
    response = client.post(
        f"/api/local-repositories/{repo_id}/versions",
        files={"file": ("r.zip", zip_bytes(files), "application/zip")},
    )
    assert response.status_code == 201, response.text


def scan(client, project_id: int, analysers=("STATIC",)) -> dict:
    response = client.post(f"/api/projects/{project_id}/scans", json={"analysers": list(analysers)})
    assert response.status_code == 201, response.text
    number = response.json()["scan_number"]
    return client.get(f"/api/projects/{project_id}/scans/{number}").json()


def findings(db) -> list[Finding]:
    db.expire_all()
    return list(db.scalars(select(Finding).order_by(Finding.id)).all())


ALL = ["STATIC", "ML", "ARCHITECTURE", "SE_STANDARDS"]
BAD = b"def run(x):\n    return eval(x)\n"
GOOD = b"def run(x):\n    return int(x)\n"


# ------------------------------------------------------------------ units


# ------------------------------------------------------------------ scan API and pipeline


def test_scan_options_report_availability(user_client, analysers):
    project_id, _ = upload_project(user_client, {"app/a.py": GOOD})
    body = user_client.get(f"/api/projects/{project_id}/scan-options").json()
    by_id = {a["id"]: a for a in body["analysers"]}
    assert by_id["STATIC"]["available"] is True
    assert by_id["ML"]["available"] is False
    assert by_id["ML"]["unavailable_reason"]
    assert body["diff_aware_supported"] is False
    assert body["active_scan"] is False


def test_full_scan_creates_open_findings(user_client, inline, db):
    project_id, _ = upload_project(user_client, {"app/a.py": BAD, "app/b.py": GOOD})
    result = scan(user_client, project_id)
    assert result["status"] == "COMPLETED"
    assert result["head_revision"] == "v1"
    assert result["analyser_runs"][0]["status"] == "DONE"
    assert result["summary"]["new"] == 1
    assert result["summary"]["by_severity"]["CRITICAL"] == 1
    rows = findings(db)
    assert len(rows) == 1
    assert rows[0].status == "OPEN"
    assert rows[0].file_path == "app/a.py"
    assert rows[0].line_start == 2
    coverage = db.scalars(select(ScanAnalyserCoverage)).all()
    assert {(c.file_path, c.coverage_status) for c in coverage} == {
        ("app/a.py", "ANALYSED"),
        ("app/b.py", "ANALYSED"),
    }
    project = user_client.get(f"/api/projects/{project_id}").json()
    assert project["open_findings"]["CRITICAL"] == 1
    assert project["last_scan"] is not None


def test_same_finding_keeps_identity_when_lines_move(user_client, inline, db):
    project_id, repo_id = upload_project(user_client, {"app/a.py": BAD})
    scan(user_client, project_id)
    first = findings(db)[0]
    new_version(user_client, repo_id, {"app/a.py": b"import os\n\n\n" + BAD})
    result = scan(user_client, project_id)
    assert result["summary"]["new"] == 0
    rows = findings(db)
    assert len(rows) == 1
    assert rows[0].fingerprint == first.fingerprint
    assert rows[0].line_start == 5
    assert rows[0].status == "OPEN"


def test_fixed_then_reopened(user_client, inline, db):
    project_id, repo_id = upload_project(user_client, {"app/a.py": BAD})
    scan(user_client, project_id)
    new_version(user_client, repo_id, {"app/a.py": GOOD})
    result = scan(user_client, project_id)
    assert result["summary"]["fixed"] == 1
    assert findings(db)[0].status == "FIXED"
    new_version(user_client, repo_id, {"app/a.py": BAD})
    result = scan(user_client, project_id)
    assert result["summary"]["reopened"] == 1
    rows = findings(db)
    assert len(rows) == 1 and rows[0].status == "OPEN" and rows[0].fixed_in_scan_id is None


def test_ignored_findings_stay_ignored(user_client, inline, db):
    project_id, _ = upload_project(user_client, {"app/a.py": BAD})
    scan(user_client, project_id)
    row = findings(db)[0]
    row.status = "IGNORED"
    db.commit()
    scan(user_client, project_id)
    assert findings(db)[0].status == "IGNORED"


def test_not_fixed_without_coverage(user_client, inline, db):
    """A file that is now excluded was not analysed, so its finding is not Fixed (FR17.4)."""
    project_id, repo_id = upload_project(user_client, {"app/a.py": BAD, "app/b.py": GOOD})
    scan(user_client, project_id)
    response = user_client.put(
        f"/api/projects/{project_id}/settings/exclusions",
        json={"exclusions": ["app/a.py"], "pr_comments_enabled": False},
    )
    assert response.status_code == 200, response.text
    result = scan(user_client, project_id)
    assert result["summary"]["fixed"] == 0
    assert findings(db)[0].status == "OPEN"


def test_not_fixed_when_only_a_different_analyser_ran(user_client, inline, db):
    project_id, repo_id = upload_project(user_client, {"app/a.py": BAD})
    scan(user_client, project_id, ["STATIC"])
    new_version(user_client, repo_id, {"app/a.py": GOOD})
    scan(user_client, project_id, ["SE_STANDARDS"])
    assert findings(db)[0].status == "OPEN"


def test_threshold_change_does_not_fix(user_client, inline, db):
    project_id, _ = upload_project(user_client, {"app/a.py": b"x = 1\n" * 30})
    settings = user_client.get(f"/api/projects/{project_id}/settings").json()
    thresholds = {**settings["thresholds"], "max_module_lines": 10}
    user_client.put(f"/api/projects/{project_id}/settings/thresholds", json=thresholds)
    scan(user_client, project_id, ["SE_STANDARDS"])
    assert findings(db)[0].status == "OPEN"
    thresholds["max_module_lines"] = 1000
    user_client.put(f"/api/projects/{project_id}/settings/thresholds", json=thresholds)
    result = scan(user_client, project_id, ["SE_STANDARDS"])
    assert result["summary"]["fixed"] == 0
    assert findings(db)[0].status == "OPEN"


def test_disabled_rule_is_not_reported_and_does_not_fix(user_client, inline, db):
    project_id, _ = upload_project(user_client, {"app/a.py": BAD})
    scan(user_client, project_id)
    response = user_client.put(
        f"/api/projects/{project_id}/settings/rules",
        json={"enabled_analysers": ALL, "rule_settings": {"CA-SEC-001": {"enabled": False}}},
    )
    assert response.status_code == 200, response.text
    result = scan(user_client, project_id)
    assert result["summary"]["reported"] == 0
    assert findings(db)[0].status == "OPEN"


def test_severity_override_applies(user_client, inline, db):
    project_id, _ = upload_project(user_client, {"app/a.py": BAD})
    user_client.put(
        f"/api/projects/{project_id}/settings/rules",
        json={
            "enabled_analysers": ALL,
            "rule_settings": {"CA-SEC-001": {"severity_override": "LOW"}},
        },
    )
    result = scan(user_client, project_id)
    assert result["summary"]["by_severity"]["LOW"] == 1
    assert findings(db)[0].severity == "LOW"


def test_failed_analyser_gives_warning_and_others_continue(user_client, inline, db):
    project_id, repo_id = upload_project(user_client, {"app/a.py": BAD})
    result = scan(user_client, project_id, ["STATIC", "ARCHITECTURE"])
    assert result["status"] == "COMPLETED_WITH_WARNINGS"
    runs = {r["analyser"]: r for r in result["analyser_runs"]}
    assert runs["STATIC"]["status"] == "DONE"
    assert runs["ARCHITECTURE"]["status"] == "FAILED"
    assert "boom" in runs["ARCHITECTURE"]["error_message"]
    assert result["warnings"][0]["type"] == "ANALYSER_FAILED"
    assert len(findings(db)) == 1


def test_all_analysers_failing_fails_the_scan(user_client, inline, db):
    project_id, _ = upload_project(user_client, {"app/a.py": BAD})
    result = scan(user_client, project_id, ["ARCHITECTURE"])
    assert result["status"] == "FAILED"
    assert result["failure_reason"] == "Every selected analyser failed."
    assert findings(db) == []


def test_everything_excluded_fails_the_scan(user_client, inline):
    project_id, _ = upload_project(user_client, {"app/a.py": BAD})
    user_client.put(
        f"/api/projects/{project_id}/settings/exclusions",
        json={"exclusions": ["app"], "pr_comments_enabled": False},
    )
    result = scan(user_client, project_id)
    assert result["status"] == "FAILED"
    assert "No Python files" in result["failure_reason"]


# ------------------------------------------------------------------ discovery and exclusions
# M5 Phase 2 (FR5.19 to FR5.21, FR11.1, FR12.3): M7's snapshot step applies the exclusions
# once; M5 indexes only the target files it is given.


@pytest.fixture
def recorded(monkeypatch):
    """The index each scan built and the target files each analyser was given."""
    seen: dict[str, list] = {"index": [], "STATIC": [], "SE_STANDARDS": []}
    real_build = scan_workflow.build_index

    def build(*args, **kwargs):
        seen["index"].append(real_build(*args, **kwargs))
        return seen["index"][-1]

    monkeypatch.setattr(scan_workflow, "build_index", build)
    for cls in (FakeStatic, FakeSE):
        real_run = cls.run

        def run(self, ctx, real_run=real_run):
            seen[self.id].append(list(ctx.target_files))
            return real_run(self, ctx)

        monkeypatch.setattr(cls, "run", run)
    return seen


def set_exclusions(client, project_id: int, exclusions: list[str]) -> None:
    response = client.put(
        f"/api/projects/{project_id}/settings/exclusions",
        json={"exclusions": exclusions, "pr_comments_enabled": False},
    )
    assert response.status_code == 200, response.text


def coverage_paths(db) -> set[str]:
    db.expire_all()
    return {c.file_path for c in db.scalars(select(ScanAnalyserCoverage)).all()}


def latest_coverage(db) -> set[str]:
    db.expire_all()
    rows = db.scalars(select(ScanAnalyserCoverage)).all()
    latest = max(r.scan_id for r in rows)
    return {r.file_path for r in rows if r.scan_id == latest}


def test_default_exclusions_can_be_removed(user_client, inline, recorded, db):
    """FR5.21: the defaults are project settings, so removing them scans venv/ too."""
    project_id, _ = upload_project(user_client, {"venv/lib/x.py": BAD, "app/a.py": GOOD})
    assert scan(user_client, project_id)["status"] == "COMPLETED"
    assert "venv/lib/x.py" not in recorded["index"][0].by_path  # excluded by default
    assert latest_coverage(db) == {"app/a.py"}

    set_exclusions(user_client, project_id, [])
    assert scan(user_client, project_id)["status"] == "COMPLETED"
    assert "venv/lib/x.py" in recorded["index"][1].by_path
    assert recorded["STATIC"][1] == ["app/a.py", "venv/lib/x.py"]
    assert latest_coverage(db) == {"app/a.py", "venv/lib/x.py"}
    assert {f.file_path for f in findings(db)} == {"venv/lib/x.py"}


def test_glob_and_path_exclusions_in_full_scan(user_client, inline, recorded, db):
    """A path, a glob and a folder/** pattern, end to end (FR5.19, FR5.20)."""
    files = {
        "app/a.py": BAD,
        "app/generated/models.py": BAD,  # path
        "app/generated/keep.py": BAD,
        "app/schema_pb2.py": BAD,  # glob
        "tests/fixtures/deep/f.py": BAD,  # folder/**
        "tests/test_a.py": BAD,
    }
    project_id, _ = upload_project(user_client, files)
    set_exclusions(
        user_client, project_id, ["app/generated/models.py", "*_pb2.py", "tests/fixtures/**"]
    )
    assert scan(user_client, project_id)["status"] == "COMPLETED"
    kept = ["app/a.py", "app/generated/keep.py", "tests/test_a.py"]
    assert sorted(recorded["index"][0].by_path) == kept
    assert recorded["STATIC"] == [kept]
    assert coverage_paths(db) == set(kept)
    assert {f.file_path for f in findings(db)} == set(kept)


def test_timeout_fails_without_changing_findings(user_client, inline, db, monkeypatch):
    project_id, repo_id = upload_project(user_client, {"app/a.py": BAD})
    scan(user_client, project_id)
    new_version(user_client, repo_id, {"app/a.py": GOOD})
    monkeypatch.setattr(scan_service, "_enqueue", lambda scan_id: None)
    response = user_client.post(f"/api/projects/{project_id}/scans", json={"analysers": ["STATIC"]})
    assert response.status_code == 201
    session = new_unit_of_work()
    try:
        run_scan(session, response.json()["id"], deadline=0)
    finally:
        session.close()
    result = user_client.get(f"/api/projects/{project_id}/scans/2").json()
    assert result["status"] == "FAILED"
    assert result["failure_reason"] == "Exceeded the 30-minute limit."
    assert findings(db)[0].status == "OPEN"


# M5 Phase 7: hand-off from M5 to the analysers (FE-4, FR11.5, FR7.1, FR7.2, FR12.7).


class Recorder(Analyser):
    """Records what it receives and tries to change the shared index and targets."""

    def __init__(self, analyser_id: str, events: list):
        self.id = analyser_id
        self.events = events

    def run(self, ctx: AnalysisContext) -> AnalyserResult:
        blocked = []
        attempts = (
            lambda: ctx.index.modules.__setitem__("x", None),
            lambda: ctx.index.by_path.pop("app/a.py"),
            lambda: ctx.index.graph.add_edge("x", "y"),
            lambda: ctx.index.graph.remove_node("app.a"),
            lambda: setattr(ctx.index, "modules", {}),
            lambda: ctx.target_files.append("x.py"),
            lambda: ctx.target_files.__setitem__(0, "x.py"),
        )
        for attempt in attempts:
            try:
                attempt()
            except (TypeError, AttributeError, nx.NetworkXError):
                blocked.append(True)
            else:
                blocked.append(False)
        self.events.append(("run", self.id, id(ctx.index), ctx.target_files, all(blocked)))
        return AnalyserResult([], list(ctx.target_files))


@pytest.fixture
def recorders(analysers):
    events: list = []
    for a in ALL:
        registry.register(Recorder(a, events))
    return events


def _saved_index_fields(db, project_id: int) -> tuple:
    db.expire_all()
    project = db.get(Project, project_id)
    return (project.index_path, project.index_revision, project.index_exclusions_hash)


def test_one_active_scan_per_project(user_client, queued):
    project_id, _ = upload_project(user_client, {"app/a.py": BAD})
    first = user_client.post(f"/api/projects/{project_id}/scans", json={"analysers": ["STATIC"]})
    assert first.status_code == 201
    assert first.json()["status"] == "QUEUED"
    second = user_client.post(f"/api/projects/{project_id}/scans", json={"analysers": ["STATIC"]})
    assert second.status_code == 409
    assert second.json()["detail"]["code"] == "scan_running"
    current = user_client.get(f"/api/projects/{project_id}/scans/current").json()
    assert current["scan_number"] == 1
    options = user_client.get(f"/api/projects/{project_id}/scan-options").json()
    assert options["active_scan"] is True


def test_active_scan_blocks_project_deletion(user_client, queued):
    project_id, _ = upload_project(user_client, {"app/a.py": BAD})
    user_client.post(f"/api/projects/{project_id}/scans", json={"analysers": ["STATIC"]})
    assert user_client.delete(f"/api/projects/{project_id}").status_code == 409


def test_stale_scan_expires(user_client, queued, db):
    project_id, _ = upload_project(user_client, {"app/a.py": BAD})
    user_client.post(f"/api/projects/{project_id}/scans", json={"analysers": ["STATIC"]})
    from datetime import UTC, datetime, timedelta

    row = db.scalar(select(Scan))
    row.queued_at = datetime.now(UTC) - timedelta(hours=2)
    db.commit()
    again = user_client.post(f"/api/projects/{project_id}/scans", json={"analysers": ["STATIC"]})
    assert again.status_code == 201
    history = user_client.get(f"/api/projects/{project_id}/scans").json()
    assert [s["status"] for s in history] == ["QUEUED", "FAILED"]


@pytest.mark.parametrize(
    ("analysers", "message"),
    [
        ([], "Select at least one"),
        (["ML"], "not available"),
        (["NOPE"], "not enabled"),
    ],
)
def test_start_scan_validation(user_client, queued, analysers, message):
    project_id, _ = upload_project(user_client, {"app/a.py": BAD})
    response = user_client.post(f"/api/projects/{project_id}/scans", json={"analysers": analysers})
    assert response.status_code == 422
    assert message in response.json()["detail"]["message"]


def test_diff_aware_not_available_yet(user_client, queued):
    project_id, _ = upload_project(user_client, {"app/a.py": BAD})
    response = user_client.post(
        f"/api/projects/{project_id}/scans",
        json={"scan_type": "DIFF_AWARE", "analysers": ["STATIC"]},
    )
    assert response.status_code == 422


def test_disabled_analyser_rejected(user_client, queued):
    project_id, _ = upload_project(user_client, {"app/a.py": BAD})
    response = user_client.put(
        f"/api/projects/{project_id}/settings/rules",
        json={"enabled_analysers": ["SE_STANDARDS"], "rule_settings": {}},
    )
    assert response.status_code == 200, response.text
    response = user_client.post(f"/api/projects/{project_id}/scans", json={"analysers": ["STATIC"]})
    assert response.status_code == 422


def test_history_filters(user_client, inline):
    project_id, _ = upload_project(user_client, {"app/a.py": BAD})
    scan(user_client, project_id)
    scan(user_client, project_id, ["ARCHITECTURE"])
    all_scans = user_client.get(f"/api/projects/{project_id}/scans").json()
    assert [s["scan_number"] for s in all_scans] == [2, 1]
    failed = user_client.get(f"/api/projects/{project_id}/scans?status=FAILED").json()
    assert [s["scan_number"] for s in failed] == [2]
    diff = user_client.get(f"/api/projects/{project_id}/scans?scan_type=DIFF_AWARE").json()
    assert diff == []


def test_scans_are_private(user_client, client, inline):
    project_id, _ = upload_project(user_client, {"app/a.py": BAD})
    scan(user_client, project_id)
    user_client.post("/api/auth/logout")
    register(client, "other@example.com")
    login(client, "other@example.com")
    assert client.get(f"/api/projects/{project_id}/scans").status_code == 404
    assert client.get(f"/api/projects/{project_id}/scans/1").status_code == 404
    response = client.post(f"/api/projects/{project_id}/scans", json={"analysers": ["STATIC"]})
    assert response.status_code == 404


# ------------------------------------------------------------------ with the real analysers


@pytest.fixture
def inline_real(monkeypatch):
    def run(scan_id: int) -> None:
        session = new_unit_of_work()
        try:
            run_scan(session, scan_id)
        finally:
            session.close()

    monkeypatch.setattr(scan_service, "_enqueue", run)


def test_full_scan_with_real_analysers(user_client, inline_real, db):
    sample = Path(__file__).parents[2] / "fixtures" / "sample_repo"
    files = {str(p.relative_to(sample)): p.read_bytes() for p in sample.rglob("*.py")}
    project_id, _ = upload_project(user_client, files)
    options = user_client.get(f"/api/projects/{project_id}/scan-options").json()
    assert [a["id"] for a in options["analysers"] if a["available"]] == [
        "STATIC",
        "ARCHITECTURE",
        "SE_STANDARDS",
    ]
    result = scan(user_client, project_id, ["STATIC", "ARCHITECTURE", "SE_STANDARDS"])
    assert result["status"] == "COMPLETED", result
    assert {r["status"] for r in result["analyser_runs"]} == {"DONE"}
    by_analyser = result["summary"]["by_analyser"]
    assert by_analyser["STATIC"] >= 20
    assert by_analyser["ARCHITECTURE"] == 1  # module cycle only: no layers configured
    assert by_analyser["SE_STANDARDS"] >= 10
    rules = {f.rule_id for f in findings(db)}
    assert {"CA-SEC-001", "CA-BUG-005", "CA-ARCH-003", "CA-SE-010"} <= rules
    # Scanning the same code again changes nothing.
    again = scan(user_client, project_id, ["STATIC", "ARCHITECTURE", "SE_STANDARDS"])
    assert again["summary"]["new"] == 0 and again["summary"]["fixed"] == 0


# ------------------------------------------------- no worker: the app asks for the run


@pytest.fixture
def request_runner(monkeypatch, analysers):
    """A server with no scan worker (JOB_RUNNER=request, as on Vercel)."""
    from app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "job_runner", "request")
    monkeypatch.setattr(scan_service, "_enqueue", None)


def test_without_a_worker_a_queued_scan_runs_when_the_app_asks(user_client, request_runner, db):
    project_id, _ = upload_project(user_client, {"app/a.py": BAD})
    started = user_client.post(f"/api/projects/{project_id}/scans", json={"analysers": ["STATIC"]})
    assert started.status_code == 201
    assert started.json()["status"] == "QUEUED"  # nothing was dispatched

    ran = user_client.post(f"/api/projects/{project_id}/scans/1/run")
    assert ran.status_code == 200, ran.text
    assert ran.json()["status"] == "COMPLETED"
    assert ran.json()["summary"]["new"] == 1

    # Asking again (a second tab, a reload) does not run it twice.
    again = user_client.post(f"/api/projects/{project_id}/scans/1/run")
    assert again.status_code == 200
    assert again.json()["finished_at"] == ran.json()["finished_at"]
    assert len(findings(db)) == 1


def test_with_a_worker_the_app_cannot_run_scans(user_client, queued):
    project_id, _ = upload_project(user_client, {"app/a.py": BAD})
    user_client.post(f"/api/projects/{project_id}/scans", json={"analysers": ["STATIC"]})
    response = user_client.post(f"/api/projects/{project_id}/scans/1/run")
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "worker_runs_scans"


def test_only_one_runner_claims_a_queued_scan(user_client, queued, db):
    from datetime import UTC, datetime

    from app.persistence.repositories import scans as scans_repo

    project_id, _ = upload_project(user_client, {"app/a.py": BAD})
    user_client.post(f"/api/projects/{project_id}/scans", json={"analysers": ["STATIC"]})
    scan_id = db.scalars(select(Scan.id)).one()
    first, second = new_unit_of_work(), new_unit_of_work()
    try:
        assert scans_repo.claim(first, scan_id, datetime.now(UTC)) is True
        first.commit()
        assert scans_repo.claim(second, scan_id, datetime.now(UTC)) is False
    finally:
        first.close()
        second.close()
