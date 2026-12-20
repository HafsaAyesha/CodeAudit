"""Module 5 inside the scan worker: parse failures, exclusions, the shared read-only index,
the indexing stage and a timeout while indexing.

Moved from tests/integration/test_scans.py (test names unchanged). The fixtures and helpers
stay in tests/outside_scope/integration/test_scans.py, which other test modules also import.
"""

import time
from pathlib import Path

from app.business.services.scans import scans as scan_service
from app.business.transactions import new_unit_of_work
from app.business.workflows import scan as scan_workflow
from app.business.workflows.scan import run_scan
from app.persistence.storage import file_store
from tests.outside_scope.integration.test_scans import (  # noqa: F401  (fixtures and helpers)
    ALL,
    BAD,
    GOOD,
    _saved_index_fields,
    analysers,
    coverage_paths,
    findings,
    inline,
    new_version,
    recorded,
    recorders,
    scan,
    set_exclusions,
    upload_project,
)


def test_parse_failure_gives_warning(user_client, inline):
    """ATC-93."""
    project_id, _ = upload_project(user_client, {"app/a.py": BAD, "app/bad.py": b"def (:\n"})
    result = scan(user_client, project_id)
    assert result["status"] == "COMPLETED_WITH_WARNINGS"
    assert result["warnings"][0]["type"] == "PARSE_FAILED"
    assert result["summary"]["unparsable_files"] == 1


def test_nothing_parses_fails_the_scan(user_client, inline):
    """ATC-94."""
    project_id, _ = upload_project(user_client, {"app/bad.py": b"def (:\n"})
    result = scan(user_client, project_id)
    assert result["status"] == "FAILED"
    assert result["failure_reason"] == "No Python file could be parsed."


def test_excluded_files_never_indexed_or_analysed(user_client, inline, recorded, db):
    """FR5.20: an excluded file is not parsed, analysed, covered or reported."""
    broken = b"def broken(:\n"
    project_id, _ = upload_project(
        user_client,
        {
            "app/a.py": BAD,
            "legacy/b.py": BAD,
            "legacy/broken.py": broken,
            "app/c_old.py": BAD,
            "app/broken_old.py": broken,
        },
    )
    set_exclusions(user_client, project_id, ["legacy/", "*_old.py"])
    result = scan(user_client, project_id, ["STATIC", "SE_STANDARDS"])
    assert result["status"] == "COMPLETED", result
    assert result["warnings"] == []  # no parse warning for the excluded broken files
    [index] = recorded["index"]
    assert list(index.by_path) == ["app/a.py"]
    assert index.parse_failures == ()
    assert sorted(index.trees) == ["app/a.py"] and sorted(index.sources) == ["app/a.py"]
    assert recorded["STATIC"] == [["app/a.py"]]
    assert recorded["SE_STANDARDS"] == [["app/a.py"]]
    assert coverage_paths(db) == {"app/a.py"}
    assert {f.file_path for f in findings(db)} == {"app/a.py"}
    assert result["summary"]["parsed_files"] == 1
    assert result["summary"]["unparsable_files"] == 0


def test_all_analysers_receive_the_same_read_only_index(user_client, inline, recorders, db):
    """ATC-95."""
    project_id, _ = upload_project(user_client, {"app/a.py": BAD, "app/b.py": b"import app.a\n"})
    result = scan(user_client, project_id, ALL)
    assert result["status"] == "COMPLETED", result
    runs = [e for e in recorders if e[0] == "run"]
    assert sorted(e[1] for e in runs) == sorted(ALL)
    assert len({e[2] for e in runs}) == 1  # one index object for every analyser
    assert {e[3] for e in runs} == {("app/a.py", "app/b.py")}  # the same target tuple
    assert all(e[4] for e in runs)  # every change attempt failed, in every analyser


def test_indexing_then_analysing_stages(user_client, inline, recorders, monkeypatch):
    real_stage = scan_workflow._stage

    def stage(uow, scan_row, name):
        recorders.append(("stage", name))
        real_stage(uow, scan_row, name)

    monkeypatch.setattr(scan_workflow, "_stage", stage)
    project_id, _ = upload_project(user_client, {"app/a.py": BAD})
    assert scan(user_client, project_id, ALL)["status"] == "COMPLETED"
    order = [e[1] if e[0] == "stage" else "run" for e in recorders]
    assert order[:3] == ["PREPARING_SNAPSHOT", "INDEXING", "ANALYSING"]
    assert order[3:7] == ["run"] * 4  # every analyser starts only after ANALYSING
    assert order[7:] == ["AGGREGATING"]


def test_timeout_during_indexing_fails_safely(user_client, inline, db, monkeypatch):
    # Phase 8 must extend this: the project's saved index fields stay unchanged.
    # (Phase 8 is already merged, so the saved index fields are checked below.)
    files = {"app/a.py": BAD, "app/b.py": BAD, "app/c.py": GOOD}
    project_id, repo_id = upload_project(user_client, files)
    assert scan(user_client, project_id)["status"] == "COMPLETED"
    before = {f.id: f.status for f in findings(db)}
    assert set(before.values()) == {"OPEN"} and len(before) == 2
    saved = _saved_index_fields(db, project_id)
    assert saved[0] is not None  # the full scan saved its index

    new_version(user_client, repo_id, {**files, "app/a.py": GOOD, "app/b.py": GOOD})
    real_monotonic = time.monotonic
    real_build = scan_workflow.build_index
    checks: list[int] = []
    roots: list[Path] = []
    built: list = []

    def build(root, rel_paths, **kwargs):
        m7_check = kwargs["check"]

        def check():
            checks.append(1)
            if len(checks) == 2:  # the deadline passes after the first file is indexed
                monkeypatch.setattr(time, "monotonic", lambda: real_monotonic() + 3600)
            m7_check()

        roots.append(root)
        built.append(real_build(root, rel_paths, **{**kwargs, "check": check}))
        return built[-1]

    monkeypatch.setattr(scan_workflow, "build_index", build)
    monkeypatch.setattr(scan_service, "_enqueue", lambda scan_id: None)
    response = user_client.post(f"/api/projects/{project_id}/scans", json={"analysers": ["STATIC"]})
    session = new_unit_of_work()
    try:
        run_scan(session, response.json()["id"], deadline=real_monotonic() + 1800)
    finally:
        session.close()
        monkeypatch.setattr(time, "monotonic", real_monotonic)

    result = user_client.get(f"/api/projects/{project_id}/scans/2").json()
    assert result["status"] == "FAILED", result
    assert result["failure_reason"] == "Exceeded the 30-minute limit."
    assert len(checks) == 2 and built == []  # stopped before the second file; no index
    assert all(r["status"] != "DONE" for r in result["analyser_runs"])
    assert {f.id: f.status for f in findings(db)} == before
    assert not roots[0].exists()  # the snapshot workspace is removed
    assert _saved_index_fields(db, project_id) == saved
    with new_unit_of_work() as uow:  # and no new blob was written (Phase 8)
        store = file_store.get_store(uow)
        assert store.keys(saved[0].rsplit("/", 1)[0] + "/") == [saved[0]]
