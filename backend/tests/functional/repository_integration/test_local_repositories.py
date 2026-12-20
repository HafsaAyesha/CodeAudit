"""Local repositories and uploads (M6): FE-1, FR3.15 to FR3.21, FR10.1, FR10.2, FR4.11;
MK3.3, MK4.2; UC Upload Local Repository; Activity 3.4, Sequence 3.15.

Requirement -> tests. Tests without a file name are in this file. ``test_m6_uploads.py``
holds the tests that also scan or request fixes (it imports ``test_scans.py``, which imports
this file). "Vitest" names a frontend test.

FR3.15 start a project from a repository:
    Vitest local-repos-tab.test.tsx "offers Create Project only for an unlinked repository,
    with it preselected (FR3.15)"; Vitest github-tab.test.tsx "shows the account, repository
    count, manage link and repositories when connected" (Create Project link with
    source=github&repo=...); Vitest project-configuration.test.tsx "creates a local project"
    (form opened with ?source=local&local=3).
FR3.16 list fields (version, upload date, size, Python files, linked project):
    test_m6_uploads.py::test_local_repository_list_shows_the_fr3_16_fields;
    test_upload_registers_version_1;
    test_version_row_records_the_sds_3_5_6_sizes (SDS 3.5.6 stored sizes).
FR3.16 "visible only to the user who uploaded them":
    test_users_cannot_see_or_touch_each_others_repositories;
    test_m6_cross_account.py::test_second_user_lists_no_local_repositories.
FR3.17 archive rules and names:
    SRS cases in tests/business_rules/repository_integration/test_archives.py (below) and
    through the API in
    test_m6_uploads.py::test_srs_rejection_cases_return_the_reason_and_store_nothing;
    names: test_names_are_unique_per_user; test_invalid_name;
    test_name_is_trimmed_and_still_unique.
FR3.18 upload progress, then success or the rejection reason:
    Vitest local-repos-tab.test.tsx "shows upload progress, then success, for a new
    repository (FR3.18)", "shows the rejection reason when the archive is refused
    (FR3.18)", "shows progress and the result for a new version (FR3.18)", "shows the
    reason for a rejected version and keeps the current one (FR3.18)".
PER-3 validation starts within 5 seconds of the upload reaching the server (marker
``benchmark``): test_per3_validation_starts_within_5_seconds_of_the_final_part (upload in
    parts); test_per3_single_request_upload_starts_validation_within_5_seconds (one request,
    new repository and new version).
FR3.19 a new version is current; unfinished fix work cancelled; fix only after a new scan:
    test_new_version_becomes_current_and_history_is_kept;
    test_ai_fixes.py::test_new_version_cancels_generating_fixes;
    test_validation.py::test_new_version_cancels_queued_validation;
    test_ai_fixes.py::test_local_project_needs_scan_of_current_version;
    test_m6_uploads.py::test_findings_can_be_fixed_only_after_a_scan_of_the_new_version.
FR3.20 version metadata kept, only the latest archive stored, scans per version:
    test_m6_uploads.py::test_version_lifecycle_keeps_metadata_and_only_the_latest_archive;
    test_new_version_keeps_the_current_archive_until_accepted;
    test_archive_stored_under_the_old_name_is_replaced.
FR3.21 delete (blocked while linked):
    test_delete_removes_repository_and_archive;
    test_m6_uploads.py::test_delete_removes_every_version_and_archive;
    test_projects.py::test_linked_local_repository_cannot_be_deleted.
FR4.11 one project per local repository:
    test_projects.py::test_local_repository_links_to_only_one_project.
FR10.1 check, extract and register: test_upload_registers_version_1;
    test_upload_in_parts_creates_repository_and_version; test_database_storage_backend;
    test_archives.py::test_accepts_a_normal_repository,
    test_safe_extract_writes_files_inside_target.
FR10.2 reject, delete and report the reason: the SRS cases below;
    test_upload_rejects_archive_without_python_and_keeps_nothing;
    test_rejected_upload_in_parts_leaves_no_parts.
Table 2.20 (ZIP Archive Rejected) a rejected upload changes nothing:
    test_m6_uploads.py::test_rejected_new_version_changes_nothing;
    test_rejected_new_version_leaves_current_unchanged.

Archive cases, SRS (FR3.17, FR10.2), in
tests/business_rules/repository_integration/test_archives.py unless named:
    not a ZIP: test_rejects_non_zip; test_upload_rejects_non_zip_filename.
    corrupt: test_rejects_corrupt_member; test_truncated_archive_is_rejected.
    over 50 MB extracted: test_rejects_over_50mb_extracted (compressed size under the cap).
    500 Python files accepted, 501 refused: test_accepts_exactly_500_python_files;
    test_rejects_more_than_500_python_files.
    no .py file: test_rejects_archive_without_python; test_rejects_an_empty_archive;
    test_only_directories_is_rejected.
    path escape: test_rejects_path_traversal; test_safe_extract_refuses_traversal.
Archive cases, defensive (ours, not named by the SRS):
    links: test_rejects_symlinks. device files: test_rejects_device_entries.
    encrypted: test_rejects_encrypted_entries. backslash paths:
    test_rejects_traversal_with_backslashes. understated header:
    test_header_that_understates_the_size_is_caught. more than 20,000 entries:
    test_rejects_more_than_20000_entries. compressed upload over 50 MB (the SDS
    archive_size_bytes limit, not FR3.17): test_rejects_compressed_archive_over_the_upload_cap;
    test_upload_in_parts_is_checked_like_a_single_upload.
"""

import io
import os
import time
import zipfile

from sqlalchemy import func, select

from app.business.services.repositories import local_repositories as local_service
from app.persistence.database.models import LocalRepository, RepositoryVersion
from app.persistence.filesystem.archives import inspect_archive
from tests.conftest import login, register


def zip_bytes(files: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, data in files.items():
            zf.writestr(name, data)
    return buf.getvalue()


GOOD = zip_bytes({"app/main.py": b"print('hi')\n", "app/util.py": b"x = 1\n"})


def upload(client, name="legacy-billing", data=GOOD, filename="repo.zip"):
    return client.post(
        "/api/local-repositories",
        data={"name": name},
        files={"file": (filename, data, "application/zip")},
    )


def test_version_row_records_the_sds_3_5_6_sizes(user_client, db):
    """SDS 3.5.6 repository_versions: archive_size_bytes is the uploaded (compressed) file,
    extracted_size_bytes the sum of its files, python_file_count the .py files. The two sizes
    are different numbers and must not be swapped (FR3.17 limits the extracted size)."""
    files = {"app/main.py": b"x = 1\n" * 2000, "app/util.py": b"y = 2\n", "README.md": b"r"}
    data = zip_bytes(files)
    assert upload(user_client, data=data).status_code == 201
    version = db.scalar(select(RepositoryVersion))
    assert version.archive_size_bytes == len(data)
    assert version.extracted_size_bytes == sum(len(v) for v in files.values())
    assert version.archive_size_bytes != version.extracted_size_bytes
    assert version.python_file_count == 2


def test_upload_registers_version_1(user_client, db):
    response = upload(user_client)
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["name"] == "legacy-billing"
    assert body["latest_version"] == 1
    assert body["current"]["python_file_count"] == 2
    assert body["linked_project"] is None
    repo = db.scalar(select(LocalRepository))
    assert repo.archive_path.endswith("/v1.zip")  # key from ids, not the file name


def test_upload_rejects_non_zip_filename(user_client):
    response = upload(user_client, filename="repo.tar.gz")
    assert response.status_code == 422
    assert response.json()["detail"]["message"] == "Only .zip files are accepted."


def test_upload_rejects_archive_without_python_and_keeps_nothing(user_client, db):
    response = upload(user_client, data=zip_bytes({"README.md": b"hi"}))
    assert response.status_code == 422
    assert response.json()["detail"]["message"] == "This archive contains no Python files."
    assert db.scalar(select(func.count()).select_from(LocalRepository)) == 0


def test_names_are_unique_per_user(user_client, client):
    assert upload(user_client).status_code == 201
    assert upload(user_client).status_code == 409
    other = client.__class__(client.app)
    register(other, email="other@example.com")
    login(other, email="other@example.com")
    assert upload(other).status_code == 201  # same name is fine for another user


def test_invalid_name(user_client):
    response = upload(user_client, name="../etc")
    assert response.status_code == 422
    assert "name" in response.json()["detail"]["fields"]


def test_new_version_becomes_current_and_history_is_kept(user_client, db):
    repo_id = upload(user_client).json()["id"]
    v2 = zip_bytes({"app/main.py": b"print('v2')\n"})
    response = user_client.post(
        f"/api/local-repositories/{repo_id}/versions",
        files={"file": ("v2.zip", v2, "application/zip")},
    )
    assert response.status_code == 201
    body = response.json()
    assert body["latest_version"] == 2
    assert [v["version_number"] for v in body["versions"]] == [2, 1]
    assert body["current"]["python_file_count"] == 1
    assert db.scalar(select(func.count()).select_from(RepositoryVersion)) == 2


def test_rejected_new_version_leaves_current_unchanged(user_client):
    repo_id = upload(user_client).json()["id"]
    response = user_client.post(
        f"/api/local-repositories/{repo_id}/versions",
        files={"file": ("bad.zip", b"garbage", "application/zip")},
    )
    assert response.status_code == 422
    listing = user_client.get("/api/local-repositories").json()
    assert listing[0]["latest_version"] == 1


def test_users_cannot_see_or_touch_each_others_repositories(user_client, client):
    repo_id = upload(user_client).json()["id"]
    other = client.__class__(client.app)
    register(other, email="other@example.com")
    login(other, email="other@example.com")
    assert other.get("/api/local-repositories").json() == []
    assert other.delete(f"/api/local-repositories/{repo_id}").status_code == 404
    assert (
        other.post(
            f"/api/local-repositories/{repo_id}/versions",
            files={"file": ("v.zip", GOOD, "application/zip")},
        ).status_code
        == 404
    )


def test_delete_removes_repository_and_archive(user_client, db, tmp_path):
    repo_id = upload(user_client).json()["id"]
    repo = db.get(LocalRepository, repo_id)
    from app.core.config import get_settings

    archive = get_settings().storage_dir + "/" + repo.archive_path
    import os

    assert os.path.exists(archive)
    assert user_client.delete(f"/api/local-repositories/{repo_id}").status_code == 204
    assert user_client.get("/api/local-repositories").json() == []
    assert not os.path.exists(archive)


def test_database_storage_backend(user_client, db, monkeypatch):
    from app.core.config import get_settings
    from app.persistence.database.models import StoredFile

    monkeypatch.setattr(get_settings(), "storage_backend", "database")
    repo_id = upload(user_client).json()["id"]
    stored = db.scalar(select(StoredFile))
    assert stored.key == f"local/1/{repo_id}/v1.zip"
    assert stored.data == GOOD
    assert user_client.delete(f"/api/local-repositories/{repo_id}").status_code == 204
    assert db.scalar(select(func.count()).select_from(StoredFile)) == 0


def test_account_deletion_removes_uploads(user_client, db):
    upload(user_client)
    assert user_client.post("/api/me/delete", json={"password": "Secret123"}).status_code == 204
    assert db.scalar(select(func.count()).select_from(LocalRepository)) == 0


# ----------------------------------------------------------------------------- uploads in parts


def upload_in_parts(client, data: bytes, part: int, filename="repo.zip") -> str:
    started = client.post("/api/uploads", json={"filename": filename, "size_bytes": len(data)})
    assert started.status_code == 201, started.text
    upload_id = started.json()["upload_id"]
    for n, i in enumerate(range(0, len(data), part)):
        r = client.put(
            f"/api/uploads/{upload_id}/parts/{n}",
            content=data[i : i + part],
            headers={"Content-Type": "application/octet-stream"},
        )
        assert r.status_code == 204, r.text
    return upload_id


import pytest  # noqa: E402

from app.core.config import get_settings  # noqa: E402
from app.persistence.database.models import StoredFile  # noqa: E402


@pytest.fixture(params=["local", "database"])
def store_backend(request, monkeypatch, tmp_path):
    monkeypatch.setattr(get_settings(), "storage_backend", request.param)
    monkeypatch.setattr(get_settings(), "storage_dir", str(tmp_path / "store"))
    return request.param


def test_upload_in_parts_creates_repository_and_version(user_client, db, store_backend):
    big = zip_bytes({f"app/m{i}.py": f"x = {i}\n".encode() * 50 for i in range(40)})
    upload_id = upload_in_parts(user_client, big, part=1000)
    r = user_client.post("/api/local-repositories", data={"name": "parts", "upload_id": upload_id})
    assert r.status_code == 201, r.text
    assert r.json()["current"]["archive_size_bytes"] == len(big)
    assert r.json()["current"]["python_file_count"] == 40

    upload_id = upload_in_parts(user_client, GOOD, part=100)
    r = user_client.post(
        f"/api/local-repositories/{r.json()['id']}/versions", data={"upload_id": upload_id}
    )
    assert r.status_code == 201 and r.json()["latest_version"] == 2
    if store_backend == "database":  # the parts are removed once the archive is stored
        keys = db.scalars(select(StoredFile.key)).all()
        assert keys and not any(k.startswith("uploads/") for k in keys)


def test_upload_in_parts_is_checked_like_a_single_upload(user_client, store_backend, monkeypatch):
    assert (
        user_client.post("/api/uploads", json={"filename": "a.tar", "size_bytes": 10}).json()[
            "detail"
        ]["message"]
        == "Only .zip files are accepted."
    )
    too_big = user_client.post("/api/uploads", json={"filename": "a.zip", "size_bytes": 60 << 20})
    assert too_big.status_code == 422

    # A missing part, an unknown upload and an archive without Python are all refused.
    started = user_client.post("/api/uploads", json={"filename": "a.zip", "size_bytes": 10})
    upload_id = started.json()["upload_id"]
    user_client.put(f"/api/uploads/{upload_id}/parts/1", content=b"x")
    r = user_client.post("/api/local-repositories", data={"name": "x", "upload_id": upload_id})
    assert r.status_code == 422 and "incomplete" in r.json()["detail"]["message"]
    r = user_client.post("/api/local-repositories", data={"name": "x", "upload_id": "../etc"})
    assert r.status_code == 404
    r = user_client.post("/api/local-repositories", data={"name": "x"})
    assert r.status_code == 422

    upload_id = upload_in_parts(user_client, zip_bytes({"README.md": b"hi"}), part=50)
    r = user_client.post("/api/local-repositories", data={"name": "x", "upload_id": upload_id})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "archive_rejected"

    # The parts' total is limited too, whatever the client said when it started.
    monkeypatch.setattr(get_settings(), "upload_max_bytes", 300)
    upload_id = upload_in_parts(user_client, b"z" * 250, part=100)
    r = user_client.put(f"/api/uploads/{upload_id}/parts/1", content=b"z" * 100)
    assert r.status_code == 204  # re-sending a part replaces it
    r = user_client.put(f"/api/uploads/{upload_id}/parts/3", content=b"z" * 100)
    assert r.status_code == 422 and "50 MB" in r.json()["detail"]["message"]
    r = user_client.post("/api/local-repositories", data={"name": "x", "upload_id": upload_id})
    assert r.status_code == 422 and "incomplete" in r.json()["detail"]["message"]


def test_parts_are_private_to_their_user(client, store_backend):
    register(client, "a@example.com")
    login(client, "a@example.com")
    upload_id = upload_in_parts(client, GOOD, part=100)
    client.post("/api/auth/logout")
    register(client, "b@example.com")
    login(client, "b@example.com")
    r = client.post("/api/local-repositories", data={"name": "steal", "upload_id": upload_id})
    assert r.status_code == 422  # b has no such upload


# ------------------------------------------------------------------ Phase 7 additions


def test_rejected_upload_in_parts_leaves_no_parts(user_client, db, store_backend):
    from app.business.transactions import UnitOfWork
    from app.persistence.storage.file_store import get_store

    upload_id = upload_in_parts(user_client, zip_bytes({"README.md": b"hi"}), part=50)
    r = user_client.post("/api/local-repositories", data={"name": "x", "upload_id": upload_id})
    assert r.json()["detail"]["message"] == "This archive contains no Python files."
    db.expire_all()
    assert get_store(UnitOfWork(db)).keys("uploads/") == []
    assert db.scalar(select(func.count()).select_from(LocalRepository)) == 0


def test_new_version_keeps_the_current_archive_until_accepted(user_client, db, store_backend):
    from app.business.transactions import UnitOfWork
    from app.persistence.storage.file_store import get_store

    repo_id = upload(user_client).json()["id"]
    bad = user_client.post(
        f"/api/local-repositories/{repo_id}/versions",
        files={"file": ("r.zip", zip_bytes({"README.md": b"no python"}), "application/zip")},
    )
    assert bad.status_code == 422
    db.expire_all()
    assert get_store(UnitOfWork(db)).keys(f"local/1/{repo_id}/") == [f"local/1/{repo_id}/v1.zip"]
    good = zip_bytes({"app/main.py": b"print('v2')\n"})
    ok = user_client.post(
        f"/api/local-repositories/{repo_id}/versions",
        files={"file": ("r.zip", good, "application/zip")},
    )
    assert ok.status_code == 201 and ok.json()["latest_version"] == 2
    db.expire_all()
    # Only the latest archive is kept (FR3.20), and it is the new one.
    assert get_store(UnitOfWork(db)).keys(f"local/1/{repo_id}/") == [f"local/1/{repo_id}/v2.zip"]
    repo = db.get(LocalRepository, repo_id)
    assert repo.archive_path.endswith("/v2.zip")


def test_archive_stored_under_the_old_name_is_replaced(user_client, db, store_backend, tmp_path):
    """Repositories uploaded before per-version keys used ".../archive.zip"."""
    from app.business.transactions import UnitOfWork
    from app.persistence.storage.file_store import get_store

    repo_id = upload(user_client).json()["id"]
    old = f"local/1/{repo_id}/archive.zip"
    (tmp_path / "a.zip").write_bytes(GOOD)
    store = get_store(UnitOfWork(db))
    store.put(old, tmp_path / "a.zip")
    store.delete_prefix(f"local/1/{repo_id}/v1.zip")
    db.get(LocalRepository, repo_id).archive_path = old
    db.commit()
    user_client.post(
        f"/api/local-repositories/{repo_id}/versions",
        files={"file": ("r.zip", GOOD, "application/zip")},
    )
    db.expire_all()
    assert get_store(UnitOfWork(db)).keys(f"local/1/{repo_id}/") == [f"local/1/{repo_id}/v2.zip"]


def test_uploaded_file_name_never_reaches_storage(user_client, db):
    r = upload(user_client, filename="../../etc/passwd.zip")
    assert r.status_code == 201
    repo = db.get(LocalRepository, r.json()["id"])
    assert repo.archive_path == f"local/1/{repo.id}/v1.zip"


def test_name_is_trimmed_and_still_unique(user_client):
    assert upload(user_client, name="  legacy-billing  ").status_code == 201
    taken = upload(user_client, name="legacy-billing")
    assert taken.status_code == 409
    message = taken.json()["detail"]["fields"]["name"]
    assert message == "You already have a repository with this name."


def test_upload_needs_a_session(client):
    assert upload(client).status_code == 401


# ------------------------------------------------------------------ PER-3 timing


@pytest.mark.benchmark
def test_per3_validation_starts_within_5_seconds_of_the_final_part(
    user_client, store_backend, monkeypatch
):
    """PER-3: archive validation starts within 5 s of the final part reaching the server.

    The last part's PUT ends the upload; validation starts when ``inspect_archive`` is
    called by the create request. The finish time is printed, not asserted."""
    filler = os.urandom(48 * 1000 * 1000)  # random, so the archive is about as large
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED) as zf:
        for i in range(5):
            zf.writestr(f"app/m{i}.py", f"x = {i}\n")
        zf.writestr("data/blob.bin", filler)
        extracted = sum(info.file_size for info in zf.infolist())
    data = buf.getvalue()
    limit = get_settings().upload_max_bytes
    assert extracted < limit and len(data) < limit

    times: dict[str, float] = {}

    def timed_inspect(path):
        times["start"] = time.perf_counter()
        try:
            return inspect_archive(path)
        finally:
            times["end"] = time.perf_counter()

    monkeypatch.setattr(local_service, "inspect_archive", timed_inspect)
    upload_id = upload_in_parts(user_client, data, part=4 * 1024 * 1024)
    last_part = time.perf_counter()
    response = user_client.post(
        "/api/local-repositories", data={"name": "per3", "upload_id": upload_id}
    )
    done = time.perf_counter()
    assert response.status_code == 201, response.text
    assert response.json()["current"]["python_file_count"] == 5

    start = times["start"] - last_part
    finish = times["end"] - times["start"]
    print(
        f"\nPER-3 [{store_backend}] archive {len(data) / 1e6:.1f} MB: start {start:.3f} s, "
        f"finish {finish:.3f} s, total {done - last_part:.3f} s"
    )
    assert start < 5.0


@pytest.mark.benchmark
@pytest.mark.parametrize("as_version", [False, True], ids=["new-repository", "new-version"])
def test_per3_single_request_upload_starts_validation_within_5_seconds(
    user_client, store_backend, monkeypatch, as_version
):
    """PER-3 for the other path: an archive of up to 4 MB (the browser's single-request
    size, ``SINGLE_UPLOAD_BYTES``) is sent in one request, as a new repository or a new
    version. The clock starts before the request is sent, so the measured time is an upper
    bound that includes the in-process transfer."""
    filler = os.urandom(4 * 1000 * 1000 - 10_000)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED) as zf:
        zf.writestr("app/main.py", "x = 1\n")
        zf.writestr("data/blob.bin", filler)
    data = buf.getvalue()
    assert len(data) <= 4 * 1024 * 1024

    repo_id = upload(user_client, name="first").json()["id"] if as_version else None
    times: dict[str, float] = {}

    def timed_inspect(path):
        times["start"] = time.perf_counter()
        return inspect_archive(path)

    monkeypatch.setattr(local_service, "inspect_archive", timed_inspect)
    sent = time.perf_counter()
    if as_version:
        response = user_client.post(
            f"/api/local-repositories/{repo_id}/versions",
            files={"file": ("repo.zip", data, "application/zip")},
        )
    else:
        response = upload(user_client, name="per3-single", data=data)
    assert response.status_code == 201, response.text
    start = times["start"] - sent
    kind = "version" if as_version else "repository"
    print(f"\nPER-3 single request [{store_backend}, {kind}]: start within {start:.3f} s")
    assert start < 5.0
