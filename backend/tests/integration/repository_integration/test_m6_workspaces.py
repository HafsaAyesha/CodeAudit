"""M6 Phase 4B: workspace cleanup on every outcome, and snapshot tests (FE-2, FR10.3, FR10.4,
FR10.8; Table 2.20 GitHub Snapshot Requested, Local Snapshot Requested, Workflow Ended)."""

import logging
import shutil
import time
from pathlib import Path

import pytest
from sqlalchemy import func, select

from app.business.services.analysis import snapshot as snapshot_service
from app.business.services.analysis.snapshot import SnapshotError
from app.business.services.scans import scans as scan_service
from app.business.transactions import UnitOfWork, new_unit_of_work
from app.business.workflows import fix_generation
from app.business.workflows import scan as scan_workflow
from app.business.workflows.scan import run_scan
from app.core.config import get_settings
from app.persistence.database.models import (
    Delivery,
    Finding,
    LocalRepository,
    PrComment,
    Scan,
    Validation,
)
from app.persistence.filesystem import workspace as fs
from app.persistence.github import client as github
from app.persistence.repositories import projects as projects_repo
from app.persistence.storage.file_store import get_store
from tests.functional.repository_integration.test_github import gh  # noqa: F401  (fixture)
from tests.outside_scope.integration import test_diff_scans as diff
from tests.outside_scope.integration.test_ai_fixes import (  # noqa: F401  (fixtures)
    add_key,
    fake,
    fix_inline,
    fix_queued,
)
from tests.outside_scope.integration.test_diff_scans import github_project, repo_gh, start  # noqa: F401
from tests.outside_scope.integration.test_scans import (  # noqa: F401  (fixtures)
    BAD,
    analysers,
    inline,
    new_version,
    scan,
    upload_project,
)
from tests.outside_scope.integration.test_validation import (  # noqa: F401
    GOOD_RUN,
    TWO,
    validate,
    validate_inline,
)


@pytest.fixture
def dirs(monkeypatch, tmp_path) -> dict[str, Path]:
    found = {"workspaces": tmp_path / "workspaces", "storage": tmp_path / "storage"}
    monkeypatch.setattr(get_settings(), "workspace_dir", str(found["workspaces"]))
    monkeypatch.setattr(get_settings(), "storage_dir", str(found["storage"]))
    monkeypatch.setattr(get_settings(), "storage_backend", "local")
    monkeypatch.setattr(fs, "CLEANUP_RETRY_SECONDS", 0)
    return found


def leftover(dirs) -> list[str]:
    root = dirs["workspaces"]
    return sorted(p.name for p in root.glob("scan-*")) if root.exists() else []


def records(db) -> dict:
    """What a cleanup must never touch: stored archives and the job records."""
    db.expire_all()
    uow = UnitOfWork(db)
    return {
        "archives": get_store(uow).keys("local/"),
        "scan_1": db.scalar(select(Scan.status).where(Scan.scan_number == 1)),
        "findings": [
            (f.id, f.fingerprint, f.status)
            for f in db.scalars(select(Finding).order_by(Finding.id))
        ],
        "pr_comments": db.scalar(select(func.count()).select_from(PrComment)),
        "deliveries": db.scalar(select(func.count()).select_from(Delivery)),
    }


# ------------------------------------------------------------------ cleanup on every scan outcome

OUTCOMES = ["completed", "snapshot", "targets", "indexing", "analysis", "timeout"]


@pytest.mark.parametrize("outcome", OUTCOMES)
def test_scan_workspace_is_removed_on_every_outcome(
    user_client, dirs, inline, monkeypatch, db, outcome
):
    """ATC-92."""
    project_id, repo_id = upload_project(user_client, {"app/a.py": BAD, "app/b.py": b"x = 1\n"})
    assert scan(user_client, project_id)["status"] == "COMPLETED"
    before = records(db)
    assert before["archives"] and before["findings"]

    analysers_used = ["STATIC"]
    expected = {"completed": "COMPLETED"}
    if outcome == "snapshot":
        db.get(LocalRepository, repo_id).archive_path = None
        db.commit()
        expected = {"failed": "The local repository archive is missing."}
    elif outcome == "targets":
        monkeypatch.setattr(get_settings(), "upload_max_python_files", 1)
        expected = {"failed": "The repository has 2 Python files after exclusions; the limit is 1."}
    elif outcome == "indexing":

        def broken_index(*args, **kwargs):
            raise RuntimeError("index broke")

        monkeypatch.setattr(scan_workflow, "build_index", broken_index)
        expected = {"failed": "Internal error: RuntimeError"}
    elif outcome == "analysis":
        analysers_used = ["ARCHITECTURE"]  # the fake Broken analyser raises
        expected = {"failed": "Every selected analyser failed."}

    if outcome == "timeout":
        monkeypatch.setattr(scan_service, "_enqueue", lambda scan_id: None)
        response = user_client.post(
            f"/api/projects/{project_id}/scans", json={"analysers": analysers_used}
        )
        assert response.status_code == 201, response.text
        session = new_unit_of_work()
        try:
            run_scan(session, response.json()["id"], deadline=time.monotonic() - 1)
        finally:
            session.close()
        result = user_client.get(f"/api/projects/{project_id}/scans/2").json()
        expected = {"failed": "Exceeded the 30-minute limit."}
    else:
        result = scan(user_client, project_id, analysers_used)

    if "completed" in expected:
        assert result["status"] == "COMPLETED", result
    else:
        assert result["status"] == "FAILED", result
        assert result["failure_reason"] == expected["failed"]
    assert dirs["workspaces"].exists()  # a workspace was made...
    assert leftover(dirs) == []  # ...and removed
    assert records(db) == before  # the archive stays stored even when its path is unset


def test_failed_first_cleanup_is_retried_and_the_scan_keeps_its_status(
    user_client, dirs, inline, monkeypatch, caplog, db
):
    project_id, _ = upload_project(user_client, {"app/a.py": BAD})
    real = shutil.rmtree
    failed: list[str] = []

    def rmtree(path, *args, **kwargs):
        if Path(path).name.startswith("scan-") and not failed:
            failed.append(str(path))
            raise PermissionError(13, "Permission denied", str(path))
        return real(path, *args, **kwargs)

    monkeypatch.setattr(fs.shutil, "rmtree", rmtree)
    with caplog.at_level(logging.WARNING, logger=fs.__name__):
        result = scan(user_client, project_id)
    assert result["status"] == "COMPLETED", result
    assert len(failed) == 1
    warnings = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert any(failed[0] in m and "retrying once" in m for m in warnings)
    assert leftover(dirs) == []


def test_cleanup_that_keeps_failing_never_changes_the_scan_result(
    user_client, dirs, inline, monkeypatch, caplog
):
    """Our policy, not the SRS's: a cleanup failure never changes the job's result."""
    project_id, _ = upload_project(user_client, {"app/a.py": BAD})
    real = shutil.rmtree

    def rmtree(path, *args, **kwargs):
        if Path(path).name.startswith("scan-"):
            raise PermissionError(13, "Permission denied", str(path))
        return real(path, *args, **kwargs)

    monkeypatch.setattr(fs.shutil, "rmtree", rmtree)
    with caplog.at_level(logging.ERROR, logger=fs.__name__):
        result = scan(user_client, project_id)
    assert result["status"] == "COMPLETED", result
    assert any("after a retry" in r.getMessage() for r in caplog.records)
    assert len(leftover(dirs)) == 1  # left for the start-up sweep


# ------------------------------------------------------------------ cleanup after validations


def _ready_fix(client, fake_providers):  # noqa: F811
    add_key(client)
    fake_providers["GEMINI"].replies = [GOOD_RUN]
    project_id, repo_id = upload_project(client, {"app/a.py": TWO})
    scan(client, project_id)
    items = client.get(f"/api/projects/{project_id}/findings").json()["items"]
    items.sort(key=lambda i: i["line_start"])
    client.post(f"/api/projects/{project_id}/fixes", json={"finding_ids": [items[0]["id"]]})
    card = client.get(f"/api/projects/{project_id}/fixes").json()["items"][0]
    assert card["status"] == "READY", card
    return project_id, repo_id, card


@pytest.mark.parametrize("fails", [False, True], ids=["completed", "failed"])
def test_validation_workspace_is_removed(
    user_client, dirs, fake, inline, fix_inline, validate_inline, db, fails
):
    project_id, repo_id, card = _ready_fix(user_client, fake)
    before = records(db)
    if fails:
        db.get(LocalRepository, repo_id).archive_path = None
        db.commit()
    response = validate(user_client, project_id, [card["id"]])
    assert response.status_code in (201, 202), response.text
    db.expire_all()
    v = db.scalar(select(Validation))
    if fails:
        assert v.status == "FAILED"
        assert v.failure_reason.endswith("The local repository archive is missing.")
    else:
        assert v.status == "COMPLETED", (v.status, v.failure_reason)
    assert leftover(dirs) == []
    assert records(db) == before


# ------------------------------------------------------------------ cleanup after fix generation


@pytest.mark.parametrize("fails", [False, True], ids=["completed", "indexing-fails"])
def test_fix_generation_workspace_is_removed(
    user_client, dirs, fake, inline, fix_inline, monkeypatch, db, fails
):
    """FR10.8 covers fix workflows too: fix generation prepares its own snapshot and deletes it
    when it ends, whether it completes or an error stops it after the snapshot was made."""
    if not fails:
        _ready_fix(user_client, fake)
        assert leftover(dirs) == []
        return
    add_key(user_client)
    fake["GEMINI"].replies = [GOOD_RUN]
    project_id, _ = upload_project(user_client, {"app/a.py": TWO})
    scan(user_client, project_id)
    before = records(db)
    items = user_client.get(f"/api/projects/{project_id}/findings").json()["items"]

    def broken_index(*_args, **_kwargs):
        raise RuntimeError("index failed")

    monkeypatch.setattr(fix_generation, "build_index", broken_index)
    r = user_client.post(
        f"/api/projects/{project_id}/fixes", json={"finding_ids": [items[0]["id"]]}
    )
    assert r.status_code < 300, r.text
    assert dirs["workspaces"].exists()  # a workspace was made, then removed
    assert leftover(dirs) == []
    assert records(db) == before
    # E9.3: the card leaves Generating for Failed with a reason, so Retry is offered.
    cards = user_client.get(f"/api/projects/{project_id}/fixes").json()["items"]
    assert [c["status"] for c in cards] == ["FAILED"]
    assert cards[0]["failure_reason"] == fix_generation.INDEX_FAILED
    assert fake["GEMINI"].replies == [GOOD_RUN]  # no provider request was sent


# ------------------------------------------------------------------ snapshots


@pytest.fixture
def downloads(monkeypatch) -> list[str]:
    refs: list[str] = []
    real = github.download_zipball

    def download_zipball(installation_id, full_name, ref, dest, limit):
        refs.append(ref)
        return real(installation_id, full_name, ref, dest, limit)

    monkeypatch.setattr(github, "download_zipball", download_zipball)
    return refs


def _move_branches(monkeypatch):
    """Point main and the PR head at new commits, as a push after the scan started would."""
    c = "c" * 40
    monkeypatch.setitem(diff.FILES, c, {"app/a.py": BAD, "app/b.py": BAD, "app/c.py": BAD})
    monkeypatch.setitem(diff.SHAS, "main", c)
    monkeypatch.setitem(diff.SHAS, "feature/refunds", c)
    monkeypatch.setitem(diff.PR["head"], "sha", c)


def test_diff_scan_downloads_the_saved_head_even_if_the_branch_moved(
    user_client, repo_gh, analysers, dirs, downloads, monkeypatch, db
):
    project_id = github_project(user_client)
    monkeypatch.setattr(scan_service, "_enqueue", lambda scan_id: None)
    response = start(user_client, project_id, diff_mode="PULL_REQUEST", pr_number=42)
    assert response.status_code == 201, response.text
    db.expire_all()
    assert db.scalar(select(Scan.head_revision)) == "b" * 40  # saved when the scan started

    _move_branches(monkeypatch)
    session = new_unit_of_work()
    try:
        run_scan(session, response.json()["id"])
    finally:
        session.close()
    assert downloads == ["b" * 40]
    db.expire_all()
    saved = db.scalar(select(Scan))
    assert saved.status == "COMPLETED", saved.failure_reason
    assert saved.head_revision == "b" * 40
    assert leftover(dirs) == []


def test_fix_validation_downloads_the_scanned_commit(
    user_client,
    repo_gh,
    inline,
    fake,
    fix_inline,
    validate_inline,
    dirs,
    downloads,
    monkeypatch,
    db,
):
    add_key(user_client)
    project_id = github_project(user_client)
    assert scan(user_client, project_id)["head_revision"] == "a" * 40
    items = user_client.get(f"/api/projects/{project_id}/findings").json()["items"]
    user_client.post(f"/api/projects/{project_id}/fixes", json={"finding_ids": [items[0]["id"]]})
    card = user_client.get(f"/api/projects/{project_id}/fixes").json()["items"][0]
    assert card["status"] == "READY", card

    _move_branches(monkeypatch)
    downloads.clear()
    response = validate(user_client, project_id, [card["id"]])
    assert response.status_code in (201, 202), response.text
    assert downloads == ["a" * 40]
    assert leftover(dirs) == []


def test_full_scan_resolves_the_branch_once_and_records_it(
    user_client, repo_gh, inline, dirs, downloads, monkeypatch, db
):
    heads: list[str] = []
    real = github.branch_head

    def branch_head(installation_id, full_name, branch):
        heads.append(branch)
        return real(installation_id, full_name, branch)

    monkeypatch.setattr(github, "branch_head", branch_head)
    project_id = github_project(user_client)
    result = scan(user_client, project_id)
    assert result["status"] == "COMPLETED", result
    assert heads == ["main"]
    assert downloads == ["a" * 40] and result["head_revision"] == "a" * 40


def _prepare(db, project_id: int):
    uow = UnitOfWork(db)
    return snapshot_service.prepare(uow, projects_repo.get(uow, project_id))


def test_local_snapshot_uses_the_latest_version(user_client, dirs, analysers, db):
    """ATC-90."""
    project_id, repo_id = upload_project(user_client, {"app/a.py": b"v = 1\n"})
    new_version(user_client, repo_id, {"app/a.py": b"v = 2\n", "app/new.py": b"x = 2\n"})
    snap = _prepare(db, project_id)
    try:
        assert snap.revision == "v2" and snap.source_type == "LOCAL"
        assert (snap.root / "app" / "a.py").read_text() == "v = 2\n"
        assert (snap.root / "app" / "new.py").exists()
    finally:
        snap.cleanup()
    assert leftover(dirs) == []


def test_missing_local_archive_fails_with_a_clear_reason(user_client, dirs, analysers, db):
    """ATC-91."""
    project_id, repo_id = upload_project(user_client, {"app/a.py": BAD})
    db.get(LocalRepository, repo_id).archive_path = None
    db.commit()
    with pytest.raises(SnapshotError) as exc:
        _prepare(db, project_id)
    assert str(exc.value) == "The local repository archive is missing."
    assert leftover(dirs) == []  # prepare removed its own workspace


def test_each_job_gets_its_own_workspace(user_client, dirs, analysers, db):
    project_id, _ = upload_project(user_client, {"app/a.py": BAD})
    first, second = _prepare(db, project_id), _prepare(db, project_id)
    try:
        assert first.workspace != second.workspace
        for snap in (first, second):
            assert snap.workspace.parent.resolve() == dirs["workspaces"].resolve()
            assert snap.workspace.name.startswith("scan-")
    finally:
        first.cleanup()
        second.cleanup()
    assert leftover(dirs) == []


def test_zipball_over_200_mb_is_stopped_before_extraction(
    user_client, repo_gh, inline, dirs, monkeypatch
):
    """The 200 MB download cap, lowered so the fake's small zipball is over it."""
    monkeypatch.setattr(snapshot_service, "GITHUB_DOWNLOAD_LIMIT", 50)
    extracted: list = []
    real = snapshot_service.safe_extract

    def spy(*args, **kwargs):
        extracted.append(args)
        return real(*args, **kwargs)

    monkeypatch.setattr(snapshot_service, "safe_extract", spy)
    project_id = github_project(user_client)
    result = scan(user_client, project_id)
    assert result["status"] == "FAILED"
    assert result["failure_reason"] == (
        "GitHub error: The repository download is larger than the size limit."
    )
    assert extracted == []
    assert leftover(dirs) == []
