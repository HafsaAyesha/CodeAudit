import io
import zipfile

from sqlalchemy import func, select

from app.persistence.database.models import LocalRepository, RepositoryVersion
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
