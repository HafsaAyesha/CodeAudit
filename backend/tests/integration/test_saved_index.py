"""Module 5 Phases 8 and 9: saving the Repository Index and reusing it in diff-aware scans.

SDS 3.5 (Repository Storage) and 3.5.8 (projects.index_path, index_revision,
index_exclusions_hash); FR11.4 (issue 31).
"""

import json

import pytest

from app.business.services.analysis import saved_index
from app.business.transactions import new_unit_of_work
from app.business.workflows import scan as scan_workflow
from app.core.config import get_settings
from app.persistence.database.models import Project
from app.persistence.storage import file_store
from tests.conftest import PASSWORD
from tests.integration.test_diff_scans import github_project, start
from tests.integration.test_diff_scans import repo_gh as repo_gh  # noqa: F401  (fixture)
from tests.integration.test_github import gh as gh  # noqa: F401  (fixture)
from tests.integration.test_scans import BAD, analysers, inline, scan, upload_project  # noqa: F401

MAIN = "a" * 40


@pytest.fixture(params=["local", "database"])
def store_backend(request, monkeypatch, tmp_path):
    monkeypatch.setattr(get_settings(), "storage_backend", request.param)
    monkeypatch.setattr(get_settings(), "storage_dir", str(tmp_path / "store"))
    return request.param


@pytest.fixture
def built(monkeypatch):
    """The Repository Index each scan built, in order."""
    indexes = []
    real = scan_workflow.build_index

    def record(*args, **kwargs):
        indexes.append(real(*args, **kwargs))
        return indexes[-1]

    monkeypatch.setattr(scan_workflow, "build_index", record)
    return indexes


def project_row(db, project_id: int) -> Project:
    db.expire_all()
    return db.get(Project, project_id)


def stored(key: str) -> bytes | None:
    with new_unit_of_work() as uow:
        return file_store.get_bytes(file_store.get_store(uow), key)


def set_exclusions(client, project_id: int, exclusions: list[str]) -> None:
    r = client.put(
        f"/api/projects/{project_id}/settings/exclusions",
        json={"exclusions": exclusions, "pr_comments_enabled": False},
    )
    assert r.status_code == 200, r.text


def pr_scan(client, project_id: int) -> dict:
    response = start(client, project_id, diff_mode="PULL_REQUEST", pr_number=42)
    assert response.status_code == 201, response.text
    number = response.json()["scan_number"]
    return client.get(f"/api/projects/{project_id}/scans/{number}").json()


def test_full_scan_saves_the_index(user_client, repo_gh, inline, db, store_backend):  # noqa: F811
    project_id = github_project(user_client)
    set_exclusions(user_client, project_id, ["venv", "docs"])
    assert project_row(db, project_id).index_path is None
    assert scan(user_client, project_id)["status"] == "COMPLETED"

    row = project_row(db, project_id)
    assert row.index_path == f"index/{row.user_id}/{project_id}/index.json"
    assert row.index_revision == MAIN
    assert row.index_exclusions_hash == saved_index.exclusions_hash(["venv", "docs"])
    data = json.loads(stored(row.index_path))
    assert data["revision"] == MAIN
    assert [m["path"] for m in data["modules"]] == ["app/a.py", "app/b.py", "app/c.py"]


def test_pull_request_scan_reuses_unchanged_entries(
    user_client,
    repo_gh,  # noqa: F811
    inline,  # noqa: F811
    db,
    built,
    store_backend,
):
    project_id = github_project(user_client)
    scan(user_client, project_id)  # full scan of main saves the index at MAIN
    body = pr_scan(user_client, project_id)  # PR #42: base MAIN, a.py and c.py changed
    assert body["status"] == "COMPLETED", body

    full, incremental = built
    assert list(full.reindexed) == ["app/a.py", "app/b.py", "app/c.py"]
    assert list(incremental.reindexed) == ["app/a.py", "app/c.py"]  # b.py came from the saved index
    assert sorted(incremental.trees) == ["app/a.py", "app/b.py", "app/c.py"]  # full context
    # Same analysis as without a saved index (test_diff_scans): only a.py is reported.
    assert body["summary"]["reported"] == 1
    # The saved index still describes main; the PR's head never replaces it.
    assert project_row(db, project_id).index_revision == MAIN


def test_pull_request_scan_without_a_saved_index_builds_in_full(
    user_client,
    repo_gh,  # noqa: F811
    inline,  # noqa: F811
    db,
    built,
):
    project_id = github_project(user_client)
    body = pr_scan(user_client, project_id)
    assert body["status"] == "COMPLETED", body
    assert list(built[0].reindexed) == ["app/a.py", "app/b.py", "app/c.py"]
    assert body["summary"]["reported"] == 1
    assert project_row(db, project_id).index_path is None  # diff-aware scans don't save


def test_changed_exclusions_mean_a_full_build(
    user_client,
    repo_gh,  # noqa: F811
    inline,  # noqa: F811
    db,
    built,
):
    project_id = github_project(user_client)
    scan(user_client, project_id)
    set_exclusions(user_client, project_id, ["docs"])
    assert pr_scan(user_client, project_id)["status"] == "COMPLETED"
    assert list(built[1].reindexed) == ["app/a.py", "app/b.py", "app/c.py"]


def test_another_base_revision_means_a_full_build(
    user_client,
    repo_gh,  # noqa: F811
    inline,  # noqa: F811
    db,
    built,
):
    project_id = github_project(user_client)
    scan(user_client, project_id)
    row = project_row(db, project_id)
    row.index_revision = "c" * 40  # saved from another commit than the PR's base
    db.commit()
    assert pr_scan(user_client, project_id)["status"] == "COMPLETED"
    assert list(built[1].reindexed) == ["app/a.py", "app/b.py", "app/c.py"]


def test_unreadable_saved_index_means_a_full_build(
    user_client,
    repo_gh,  # noqa: F811
    inline,  # noqa: F811
    db,
    built,
):
    project_id = github_project(user_client)
    scan(user_client, project_id)
    key = project_row(db, project_id).index_path
    with new_unit_of_work() as uow:
        file_store.put_bytes(file_store.get_store(uow), key, b"{broken")
        uow.commit()
    assert pr_scan(user_client, project_id)["status"] == "COMPLETED"
    assert list(built[1].reindexed) == ["app/a.py", "app/b.py", "app/c.py"]


def test_local_project_saves_its_version(user_client, inline, db):  # noqa: F811
    project_id, _ = upload_project(user_client, {"app/a.py": BAD})
    assert scan(user_client, project_id)["status"] == "COMPLETED"
    assert project_row(db, project_id).index_revision == "v1"


def test_failed_scan_saves_nothing(user_client, inline, db, monkeypatch):  # noqa: F811
    project_id, _ = upload_project(user_client, {"app/a.py": b"def broken(:\n"})
    assert scan(user_client, project_id)["status"] == "FAILED"  # no file could be parsed
    assert project_row(db, project_id).index_path is None


def test_a_failed_save_does_not_fail_the_scan(user_client, inline, db, monkeypatch):  # noqa: F811
    def broken_save(*args, **kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(saved_index, "save", broken_save)
    project_id, _ = upload_project(user_client, {"app/a.py": BAD})
    assert scan(user_client, project_id)["status"] == "COMPLETED"
    assert project_row(db, project_id).index_path is None


def test_index_is_deleted_with_the_project(user_client, inline, db, store_backend):  # noqa: F811
    project_id, _ = upload_project(user_client, {"app/a.py": BAD})
    scan(user_client, project_id)
    key = project_row(db, project_id).index_path
    assert stored(key) is not None
    assert user_client.delete(f"/api/projects/{project_id}").status_code == 204
    assert stored(key) is None


def test_index_is_deleted_with_the_account(user_client, inline, db, store_backend):  # noqa: F811
    project_id, _ = upload_project(user_client, {"app/a.py": BAD})
    scan(user_client, project_id)
    key = project_row(db, project_id).index_path
    db.rollback()
    assert user_client.post("/api/me/delete", json={"password": PASSWORD}).status_code == 204
    assert stored(key) is None
