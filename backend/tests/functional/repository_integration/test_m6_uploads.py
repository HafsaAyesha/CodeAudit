"""M6 Phase 3A: rejected uploads, list fields, the version lifecycle, fixes after a new
version and deletion (FR3.16, FR3.17, FR3.19 to FR3.21, FR10.2; Table 2.20).

These live apart from ``test_local_repositories.py`` because they scan and request fixes
through helpers in ``test_scans.py`` and ``test_ai_fixes.py``, and ``test_scans.py`` already
imports ``test_local_repositories.py``. The requirement-to-test table is in the docstring of
``test_local_repositories.py``.
"""

import io
import tempfile
import zipfile

import pytest
from sqlalchemy import func, select

from app.business.transactions import UnitOfWork
from app.core.config import get_settings
from app.persistence.database.models import (
    Finding,
    FixSuggestion,
    LocalRepository,
    RepositoryVersion,
    Scan,
    StoredFile,
)
from app.persistence.storage.file_store import get_store
from tests.functional.repository_integration.test_local_repositories import (  # noqa: F401  (fixture)
    store_backend,
    upload,
    upload_in_parts,
    zip_bytes,
)
from tests.outside_scope.integration.test_ai_fixes import (  # noqa: F401  (fixtures)
    BAD,
    add_key,
    fake,
    fix_inline,
    fix_queued,
)
from tests.outside_scope.integration.test_scans import (  # noqa: F401  (fixtures)
    analysers,
    inline,
    scan,
    upload_project,
)


def _deflated(files: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, data in files.items():
            zf.writestr(name, data)
    return buf.getvalue()


def _corrupt() -> bytes:
    data = bytearray(zip_bytes({"app/a.py": b"print('hello world')\n" * 50}))
    data[60] ^= 0xFF  # inside the compressed data of the only member
    return bytes(data)


def _store_keys(db, prefix: str) -> list[str]:
    db.expire_all()
    return get_store(UnitOfWork(db)).keys(prefix)


# ------------------------------------------------------------------ SRS cases through the API

SRS_CASES = {
    "corrupt": (_corrupt, {}, "This archive is corrupt."),
    "extracted_over_50mb": (
        lambda: _deflated({"app/a.py": b"0" * 5000}),  # compresses to far below the cap
        {"upload_max_bytes": 1000},
        "This archive is larger than 50 MB when extracted.",
    ),
    "501_python_files": (
        lambda: zip_bytes({f"m{i}.py": b"" for i in range(3)}),
        {"upload_max_python_files": 2},  # 3 of 2 stands for 501 of 500
        "This archive contains 3 Python files; the limit is 2.",
    ),
    "no_python_file": (
        lambda: zip_bytes({"README.md": b"hi"}),
        {},
        "This archive contains no Python files.",
    ),
    "path_escape": (
        lambda: zip_bytes({"app/a.py": b"x = 1\n", "../evil.py": b"x"}),
        {},
        "This archive contains unsafe file paths.",
    ),
}


@pytest.mark.parametrize("case", list(SRS_CASES))
def test_srs_rejection_cases_return_the_reason_and_store_nothing(
    user_client, db, store_backend, monkeypatch, case
):
    """FR3.17, FR10.2: each SRS rejection case answers with its reason and stores nothing."""
    make, limits, reason = SRS_CASES[case]
    for name, value in limits.items():
        monkeypatch.setattr(get_settings(), name, value)
    response = upload(user_client, data=make())
    assert response.status_code in (400, 422)
    assert response.json()["detail"]["code"] == "archive_rejected"
    assert response.json()["detail"]["message"] == reason
    assert len(make()) < 1000 or case != "extracted_over_50mb"  # under the compressed cap
    db.expire_all()
    for model in (LocalRepository, RepositoryVersion, StoredFile):
        assert db.scalar(select(func.count()).select_from(model)) == 0, model.__name__
    assert _store_keys(db, "local/") == [] and _store_keys(db, "uploads/") == []


# ------------------------------------------------------- a rejected upload changes nothing


def _snapshot(db) -> dict:
    db.expire_all()
    return {
        "scans": [
            (s.scan_number, s.status, s.head_revision)
            for s in db.scalars(select(Scan).order_by(Scan.id))
        ],
        "findings": [(f.id, f.status) for f in db.scalars(select(Finding).order_by(Finding.id))],
        "fixes": [
            (x.id, x.status, x.failure_reason)
            for x in db.scalars(select(FixSuggestion).order_by(FixSuggestion.id))
        ],
        "versions": [
            (v.version_number, v.archive_size_bytes)
            for v in db.scalars(select(RepositoryVersion).order_by(RepositoryVersion.id))
        ],
    }


def test_rejected_new_version_changes_nothing(
    user_client, db, store_backend, fake, inline, fix_queued, monkeypatch, tmp_path
):
    """Table 2.20 (ZIP Archive Rejected): the reason is returned and nothing changes."""
    upload_tmp = tmp_path / "tmp"
    upload_tmp.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(upload_tmp))
    add_key(user_client)
    project_id, repo_id = upload_project(user_client, {"app/a.py": BAD})
    first = scan(user_client, project_id)
    assert first["status"] == "COMPLETED", first
    items = user_client.get(f"/api/projects/{project_id}/findings").json()["items"]
    assert items
    # A fix request still being generated; a new version would cancel it (FR3.19).
    requested = user_client.post(
        f"/api/projects/{project_id}/fixes", json={"finding_ids": [items[0]["id"]]}
    )
    assert requested.status_code == 202, requested.text
    before = _snapshot(db)
    v1_key = f"local/1/{repo_id}/v1.zip"
    assert _store_keys(db, f"local/1/{repo_id}/") == [v1_key]

    bad = zip_bytes({"README.md": b"no python"})
    single = user_client.post(
        f"/api/local-repositories/{repo_id}/versions",
        files={"file": ("r.zip", bad, "application/zip")},
    )
    upload_id = upload_in_parts(user_client, bad, part=50)
    in_parts = user_client.post(
        f"/api/local-repositories/{repo_id}/versions", data={"upload_id": upload_id}
    )
    for response in (single, in_parts):
        assert response.status_code == 422
        assert response.json()["detail"]["message"] == "This archive contains no Python files."

    listing = user_client.get("/api/local-repositories").json()
    assert listing[0]["latest_version"] == 1
    assert [v["version_number"] for v in listing[0]["versions"]] == [1]
    assert _snapshot(db) == before  # scans, findings, fix records and versions unchanged
    assert _store_keys(db, "uploads/") == []
    assert _store_keys(db, f"local/1/{repo_id}/") == [v1_key]
    assert db.get(LocalRepository, repo_id).archive_path == v1_key
    assert list(upload_tmp.glob("codeaudit-upload-*")) == []

    second = scan(user_client, project_id)
    assert second["status"] == "COMPLETED", second
    assert second["head_revision"] == "v1"


# ------------------------------------------------------------------ FR3.16 list fields


def test_local_repository_list_shows_the_fr3_16_fields(user_client):
    big = zip_bytes({"app/a.py": b"x = 1\n", "app/b.py": b"y = 2\n", "README.md": b"hi"})
    linked = upload(user_client, name="linked-repo", data=big).json()
    created = user_client.post(
        "/api/projects",
        json={"name": "billing", "source_type": "LOCAL", "local_repository_id": linked["id"]},
    )
    assert created.status_code == 201, created.text
    small = zip_bytes({"main.py": b"print(1)\n"})
    free = upload(user_client, name="free-repo", data=small).json()

    by_name = {r["name"]: r for r in user_client.get("/api/local-repositories").json()}
    assert set(by_name) == {"linked-repo", "free-repo"}
    for name, data, files, project in (
        ("linked-repo", big, 2, "billing"),
        ("free-repo", small, 1, None),
    ):
        row = by_name[name]
        assert row["latest_version"] == 1
        assert row["current"]["version_number"] == 1
        assert row["current"]["uploaded_at"]  # upload date
        assert row["current"]["archive_size_bytes"] == len(data)
        assert row["current"]["python_file_count"] == files
        assert row["linked_project"] == project
    assert by_name["free-repo"]["id"] == free["id"]


# ------------------------------------------------------------------ FR3.20 version lifecycle


def test_version_lifecycle_keeps_metadata_and_only_the_latest_archive(
    user_client, db, store_backend, inline
):
    v1 = {"app/a.py": BAD}
    project_id, repo_id = upload_project(user_client, v1)
    first = scan(user_client, project_id)
    assert first["status"] == "COMPLETED" and first["head_revision"] == "v1"

    v2 = zip_bytes({"app/a.py": BAD, "app/b.py": b"x = 1\n"})
    added = user_client.post(
        f"/api/local-repositories/{repo_id}/versions",
        files={"file": ("r.zip", v2, "application/zip")},
    )
    assert added.status_code == 201, added.text
    versions = {v["version_number"]: v for v in added.json()["versions"]}
    assert set(versions) == {1, 2}
    assert versions[1]["uploaded_at"] and versions[2]["uploaded_at"]
    assert versions[1]["archive_size_bytes"] == len(zip_bytes(v1))
    assert versions[2]["archive_size_bytes"] == len(v2)
    assert versions[1]["scan_numbers"] == [first["scan_number"]]
    assert versions[2]["scan_numbers"] == []
    assert _store_keys(db, f"local/1/{repo_id}/") == [f"local/1/{repo_id}/v2.zip"]
    db.expire_all()
    assert db.scalar(select(Scan.head_revision)) == "v1"  # scan #1 still records version 1

    second = scan(user_client, project_id)
    assert second["status"] == "COMPLETED" and second["head_revision"] == "v2"
    listing = user_client.get("/api/local-repositories").json()[0]
    versions = {v["version_number"]: v for v in listing["versions"]}
    assert versions[1]["scan_numbers"] == [first["scan_number"]]
    assert versions[2]["scan_numbers"] == [second["scan_number"]]


# ------------------------------------------------------------------ FR3.19 fixes after a new scan


def test_findings_can_be_fixed_only_after_a_scan_of_the_new_version(
    user_client, fake, inline, fix_inline
):
    add_key(user_client)
    project_id, repo_id = upload_project(user_client, {"app/a.py": BAD})
    scan(user_client, project_id)
    old = user_client.get(f"/api/projects/{project_id}/findings").json()["items"]
    added = user_client.post(
        f"/api/local-repositories/{repo_id}/versions",
        files={"file": ("r.zip", zip_bytes({"app/a.py": BAD}), "application/zip")},
    )
    assert added.status_code == 201

    refused = user_client.post(
        f"/api/projects/{project_id}/fixes", json={"finding_ids": [old[0]["id"]]}
    )
    assert refused.status_code == 409
    assert refused.json()["detail"]["code"] == "scan_outdated"

    scanned = scan(user_client, project_id)
    assert scanned["head_revision"] == "v2"
    current = user_client.get(f"/api/projects/{project_id}/findings").json()["items"]
    accepted = user_client.post(
        f"/api/projects/{project_id}/fixes", json={"finding_ids": [current[0]["id"]]}
    )
    assert accepted.status_code == 202, accepted.text
    card = user_client.get(f"/api/projects/{project_id}/fixes").json()["items"][0]
    assert card["status"] == "READY", card
    # The first scan stays as history.
    assert user_client.get(f"/api/projects/{project_id}/scans/1").status_code == 200


# ------------------------------------------------------------------ FR3.21 deletion


def test_delete_removes_every_version_and_archive(user_client, db, store_backend):
    repo_id = upload(user_client).json()["id"]
    added = user_client.post(
        f"/api/local-repositories/{repo_id}/versions",
        files={"file": ("r.zip", zip_bytes({"app/main.py": b"x = 2\n"}), "application/zip")},
    )
    assert added.status_code == 201 and added.json()["latest_version"] == 2
    db.expire_all()
    assert db.scalar(select(func.count()).select_from(RepositoryVersion)) == 2

    assert user_client.delete(f"/api/local-repositories/{repo_id}").status_code == 204
    db.expire_all()
    assert db.scalar(select(func.count()).select_from(RepositoryVersion)) == 0
    assert db.scalar(select(func.count()).select_from(LocalRepository)) == 0
    assert _store_keys(db, f"local/1/{repo_id}/") == []
    assert _store_keys(db, "local/") == [] and _store_keys(db, "uploads/") == []
