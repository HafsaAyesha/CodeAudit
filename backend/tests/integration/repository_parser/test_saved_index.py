"""Module 5 Phases 8 and 9: saving the Repository Index and reusing it in diff-aware scans.

SDS 3.5 (Repository Storage) and 3.5.8 (projects.index_path, index_revision,
index_exclusions_hash); FR11.4 (issue 31).
"""

import gzip
import json
import re
from pathlib import Path

import pytest

from app.business.services.analysis import saved_index
from app.business.transactions import new_unit_of_work
from app.business.workflows import scan as scan_workflow
from app.core.config import get_settings
from app.persistence.database.models import Project, StoredFile
from app.persistence.repositories import projects as projects_repo
from app.persistence.storage import file_store, index_store
from tests.conftest import PASSWORD
from tests.functional.repository_integration.test_github import gh as gh  # noqa: F401  (fixture)
from tests.functional.repository_integration.test_local_repositories import zip_bytes
from tests.outside_scope.integration.test_diff_scans import github_project, start
from tests.outside_scope.integration.test_diff_scans import repo_gh as repo_gh  # noqa: F401  (fixture)
from tests.outside_scope.integration.test_scans import (  # noqa: F401
    BAD,
    GOOD,
    analysers,
    inline,
    new_version,
    scan,
    upload_project,
)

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


def test_successful_scan_saves_index(user_client, repo_gh, inline, db, store_backend):  # noqa: F811
    project_id = github_project(user_client)
    set_exclusions(user_client, project_id, ["venv", "docs"])
    assert project_row(db, project_id).index_path is None
    result = scan(user_client, project_id)
    assert result["status"] == "COMPLETED"

    row = project_row(db, project_id)
    assert re.fullmatch(
        rf"index/{row.user_id}/{project_id}/[0-9a-f]{{32}}\.json\.gz", row.index_path
    )
    assert row.index_revision == result["head_revision"] == MAIN
    assert row.index_exclusions_hash == saved_index.exclusions_hash(["venv", "docs"])
    blob = stored(row.index_path)
    assert blob[:2] == b"\x1f\x8b"  # a gzip blob in Repository Storage
    data = json.loads(gzip.decompress(blob))
    assert data["revision"] == MAIN
    assert [m["path"] for m in data["modules"]] == ["app/a.py", "app/b.py", "app/c.py"]
    if store_backend == "database":
        db.expire_all()
        assert db.get(StoredFile, row.index_path).size_bytes == len(blob)
    # The index is not a JSON payload on the project row: only the three short fields exist.
    json_columns = [c.name for c in Project.__table__.columns if "JSON" in str(c.type).upper()]
    assert json_columns == []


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


# M5 Phase 8A: index_store, on both storage backends (the database one is production).

USER_ID = 990001  # storage keys only; no user row is needed


def test_index_store_write_makes_a_new_key_each_time(store_backend):
    with new_unit_of_work() as uow:
        first = index_store.write(uow, USER_ID, 7, b"one")
        second = index_store.write(uow, USER_ID, 7, b"two")
        uow.commit()
    assert first != second
    for key in (first, second):
        assert key.startswith(f"index/{USER_ID}/7/") and key.endswith(".json.gz")
    with new_unit_of_work() as uow:
        assert (index_store.read(uow, first), index_store.read(uow, second)) == (b"one", b"two")
        index_store.delete_user_indexes(uow, USER_ID)
        uow.commit()


def test_index_store_read_raises_on_a_missing_key(store_backend):
    with new_unit_of_work() as uow, pytest.raises(FileNotFoundError):
        index_store.read(uow, f"index/{USER_ID}/7/missing.json.gz")


def test_index_store_delete_others_keeps_only_the_given_key(store_backend):
    with new_unit_of_work() as uow:
        keys = [index_store.write(uow, USER_ID, 7, b"x") for _ in range(3)]
        other_project = index_store.write(uow, USER_ID, 8, b"y")
        uow.commit()
        index_store.delete_others(uow, USER_ID, 7, keep_key=keys[1])
        uow.commit()
        store = file_store.get_store(uow)
        assert store.keys(f"index/{USER_ID}/7/") == [keys[1]]
        assert store.keys(f"index/{USER_ID}/8/") == [other_project]  # other projects untouched
        index_store.delete_project_indexes(uow, USER_ID, 8)
        index_store.delete_user_indexes(uow, USER_ID)
        uow.commit()
        assert store.keys(f"index/{USER_ID}/") == []


# M5 Phase 8B: save after completion with a compare-and-set guard, load_index, clean-up and
# deletion, on both storage backends.


def index_keys(prefix: str) -> list[str]:
    with new_unit_of_work() as uow:
        return file_store.get_store(uow).keys(prefix)


def project_entity(project_id: int):
    with new_unit_of_work() as uow:
        return projects_repo.get(uow, project_id)


def load(project, revision="v1", digest=None):
    digest = digest if digest is not None else project.index_exclusions_hash
    with new_unit_of_work() as uow:
        return saved_index.load_index(uow, project, revision, digest, Path("."))


def _bad_blob(project, how: str) -> None:
    with new_unit_of_work() as uow:
        if how == "deleted_blob":
            index_store.delete(uow, project.index_path)
        elif how == "corrupt":
            file_store.put_bytes(file_store.get_store(uow), project.index_path, b"\x1f\x8bjunk")
        elif how == "format_0":
            data = json.loads(gzip.decompress(index_store.read(uow, project.index_path)))
            data["format"] = 0
            raw = gzip.compress(json.dumps(data).encode())
            file_store.put_bytes(file_store.get_store(uow), project.index_path, raw)
        uow.commit()


@pytest.mark.parametrize(
    "case",
    [
        "usable",
        "missing_path",
        "deleted_blob",
        "corrupt",
        "format_0",
        "wrong_revision",
        "wrong_hash",
        "other_project_key",
        "other_user_key",
    ],
)
def test_load_index_usable_and_unusable(user_client, inline, db, store_backend, case):  # noqa: F811
    project_id, _ = upload_project(user_client, {"app/a.py": BAD, "app/b.py": b"import app.a\n"})
    assert scan(user_client, project_id)["status"] == "COMPLETED"
    project = project_entity(project_id)
    revision, digest = "v1", project.index_exclusions_hash  # the project's default exclusions
    if case == "missing_path":
        project.index_path = None
    elif case in ("deleted_blob", "corrupt", "format_0"):
        _bad_blob(project, case)
    elif case == "wrong_revision":
        revision = "v2"
    elif case == "wrong_hash":
        digest = saved_index.exclusions_hash(["only-this-folder"])
    elif case in ("other_project_key", "other_user_key"):
        # A valid blob, but stored under another project's or user's prefix.
        user_id, other_project = project.user_id, project.id + 1000
        if case == "other_user_key":
            user_id = project.user_id + 1000
        with new_unit_of_work() as uow:
            project.index_path = index_store.write(
                uow, user_id, other_project, index_store.read(uow, project.index_path)
            )
            uow.commit()

    loaded = load(project, revision, digest)
    if case == "usable":
        assert loaded is not None
        assert set(loaded.by_path) == {"app/a.py", "app/b.py"}
        assert ("app.b", "app.a") in loaded.graph.edges
        assert dict(loaded.trees) == {} and loaded.revision == "v1"
    else:
        assert loaded is None
    with new_unit_of_work() as uow:  # leave no blobs under the made-up prefixes
        index_store.delete_user_indexes(uow, project.user_id + 1000)
        uow.commit()


@pytest.mark.parametrize("step", ["write", "metadata"])
def test_failed_save_keeps_previous_index(
    user_client,
    inline,
    db,
    store_backend,
    monkeypatch,
    step,  # noqa: F811
):
    project_id, repo_id = upload_project(user_client, {"app/a.py": BAD})
    assert scan(user_client, project_id)["status"] == "COMPLETED"
    first = project_entity(project_id)

    def broken(*args, **kwargs):
        raise OSError("disk full")

    if step == "write":
        monkeypatch.setattr(index_store, "write", broken)
    else:  # the blob is written, then recording it on the project fails
        monkeypatch.setattr(projects_repo, "get_for_update", broken)
    new_version(user_client, repo_id, {"app/a.py": GOOD})
    assert scan(user_client, project_id)["status"] == "COMPLETED"  # the scan still completes

    row = project_row(db, project_id)
    assert (row.index_path, row.index_revision) == (first.index_path, "v1")
    assert load(first) is not None  # scan 1's index still loads
    assert index_keys(f"index/{row.user_id}/{project_id}/") == [first.index_path]


def test_older_job_cannot_overwrite_newer_index(
    user_client,
    inline,
    db,
    store_backend,
    monkeypatch,  # noqa: F811
):
    project_id, repo_id = upload_project(user_client, {"app/a.py": BAD})
    assert scan(user_client, project_id)["status"] == "COMPLETED"
    real_build = scan_workflow.build_index
    newer = {}

    def build_while_another_job_saves(*args, **kwargs):
        index = real_build(*args, **kwargs)
        with new_unit_of_work() as uow:  # another job saves a newer index meanwhile
            project = projects_repo.get(uow, project_id)
            newer["key"] = index_store.write(uow, project.user_id, project_id, b"newer")
            project.index_path, project.index_revision = newer["key"], "newer"
            projects_repo.save(uow, project)
            uow.commit()
        return index

    monkeypatch.setattr(scan_workflow, "build_index", build_while_another_job_saves)
    new_version(user_client, repo_id, {"app/a.py": GOOD})
    assert scan(user_client, project_id)["status"] == "COMPLETED"

    row = project_row(db, project_id)
    assert (row.index_path, row.index_revision) == (newer["key"], "newer")  # not overwritten
    assert index_keys(f"index/{row.user_id}/{project_id}/") == [newer["key"]]  # scan 2's dropped


def test_failed_or_timed_out_scan_saves_nothing(user_client, inline, db, store_backend):  # noqa: F811
    # The timeout case is test_timeout_during_indexing_fails_safely in test_scans.py.
    project_id, repo_id = upload_project(user_client, {"app/a.py": BAD})
    assert scan(user_client, project_id)["status"] == "COMPLETED"
    row = project_row(db, project_id)
    before = (row.index_path, row.index_revision, row.index_exclusions_hash)
    new_version(user_client, repo_id, {"app/a.py": b"def broken(:\n"})
    assert scan(user_client, project_id)["status"] == "FAILED"  # no file could be parsed
    row = project_row(db, project_id)
    assert (row.index_path, row.index_revision, row.index_exclusions_hash) == before
    assert index_keys(f"index/{row.user_id}/{project_id}/") == [before[0]]  # no new blob


def test_old_indexes_cleaned_up(user_client, inline, db, store_backend):  # noqa: F811
    project_id, repo_id = upload_project(user_client, {"app/a.py": BAD})
    paths = []
    for version in (BAD, GOOD, BAD):
        if paths:
            new_version(user_client, repo_id, {"app/a.py": version})
        assert scan(user_client, project_id)["status"] == "COMPLETED"
        paths.append(project_row(db, project_id).index_path)
    row = project_row(db, project_id)
    assert len(set(paths)) == 3 and row.index_revision == "v3"
    assert index_keys(f"index/{row.user_id}/{project_id}/") == [paths[-1]]


def test_project_and_account_deletion_remove_indexes(user_client, inline, db, store_backend):  # noqa: F811
    first, _ = upload_project(user_client, {"app/a.py": BAD})
    scan(user_client, first)
    user_id = project_row(db, first).user_id
    repo = user_client.post(
        "/api/local-repositories",
        data={"name": "second-repo"},
        files={"file": ("r.zip", zip_bytes({"app/b.py": BAD}), "application/zip")},
    ).json()["id"]
    second = user_client.post(
        "/api/projects",
        json={"name": "second", "source_type": "LOCAL", "local_repository_id": repo},
    ).json()["id"]
    scan(user_client, second)
    assert len(index_keys(f"index/{user_id}/")) == 2
    db.rollback()
    assert user_client.delete(f"/api/projects/{first}").status_code == 204
    assert index_keys(f"index/{user_id}/{first}/") == []
    assert len(index_keys(f"index/{user_id}/{second}/")) == 1
    db.rollback()
    assert user_client.post("/api/me/delete", json={"password": PASSWORD}).status_code == 204
    assert index_keys(f"index/{user_id}/") == []
