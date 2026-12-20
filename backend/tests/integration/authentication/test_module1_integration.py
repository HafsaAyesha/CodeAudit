"""Module 1 integration (Phase 9): workflows A to F end to end, and cross-user checks of every
Module 1 endpoint that takes an ID or acts on a user's resources (SEC-1)."""

from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.business.services.profile import provider_keys
from app.business.transactions import UnitOfWork
from app.main import create_app
from app.persistence.database.models import (
    GitHubConnection,
    LocalRepository,
    PasswordResetToken,
    Project,
    ProviderKey,
    RepositoryVersion,
    User,
    UserSession,
)
from app.persistence.storage.file_store import get_store
from tests.conftest import PASSWORD, login, register
from tests.functional.authentication.test_auth_flows import _reset_token
from tests.functional.repository_integration.test_github import _github_project, connect, gh  # noqa: F401  (fixture)
from tests.functional.repository_integration.test_local_repositories import upload
from tests.outside_scope.integration.test_ai_fixes import add_key, fake  # noqa: F401  (fixture)
from tests.outside_scope.integration.test_scans import analysers, zip_bytes  # noqa: F401  (fixture)

GOOD = zip_bytes({"app/a.py": b"def run(x):\n    return int(x)\n"})


def count(db, model) -> int:
    db.expire_all()
    return db.scalar(select(func.count()).select_from(model))


# ------------------------------------------------------------------ workflows


def test_workflow_a_new_user(client):
    """ATC-101: Register, log in, dashboard, profile, settings, log out; settings survive a
    new login."""
    assert register(client).status_code == 201
    assert client.get("/api/me").status_code == 401  # registering does not sign in
    assert login(client).status_code == 200
    assert client.get("/api/projects").status_code == 200  # dashboard project list
    assert client.get("/api/me").json()["email"] == "sara@example.com"

    profile = client.put("/api/me", json={"full_name": "Sara A.", "email": "sara@example.com"})
    assert profile.status_code == 200
    settings = {"theme": "DARK", "default_findings_filters": {"severity": ["HIGH"]}}
    assert client.put("/api/me/settings", json=settings).status_code == 200

    assert client.post("/api/auth/logout").status_code == 204
    assert client.get("/api/me").status_code == 401
    assert client.get("/api/projects").status_code == 401

    login(client)
    me = client.get("/api/me").json()
    assert (me["full_name"], me["theme"]) == ("Sara A.", "DARK")
    assert me["default_findings_filters"]["severity"] == ["HIGH"]


def test_workflow_b_password_recovery(client, outbox):
    register(client)
    login(client)
    assert (
        client.post("/api/auth/forgot-password", json={"email": "sara@example.com"}).status_code
        == 202
    )
    token = _reset_token(outbox)
    assert client.get(f"/api/auth/reset-password/{token}").json() == {"valid": True}
    body = {"token": token, "password": "NewPass456", "confirm_password": "NewPass456"}
    assert client.post("/api/auth/reset-password", json=body).status_code == 200
    assert client.get("/api/me").status_code == 401  # the earlier session ended
    assert login(client).status_code == 401
    assert login(client, password="NewPass456").status_code == 200
    assert client.get("/api/me").status_code == 200


def test_workflow_c_github_to_project(user_client, gh, analysers):
    assert connect(user_client).status_code in (302, 303, 307)
    conn = user_client.get("/api/github/connection").json()
    assert conn["connected"] and conn["account_login"] == "acme-labs"

    repos = user_client.get("/api/github/repositories").json()["repositories"]
    assert [r["full_name"] for r in repos] == [
        "acme-labs/payments-service",
        "acme-labs/shared-utils",
    ]
    assert all(r["project"] is None for r in repos)

    project = _github_project(user_client)
    assert project.status_code == 201, project.text
    refreshed = user_client.get("/api/github/repositories").json()
    marked = {r["full_name"]: r["project"] for r in refreshed["repositories"]}
    assert marked["acme-labs/payments-service"] == "payments-service"

    # Access removed on GitHub: the repository drops out and can't be used for a new project.
    gh.repos = gh.repos[1:]
    user_client.get("/api/github/repositories")
    again = _github_project(user_client, "acme-labs/payments-service")
    assert again.status_code == 409

    # Revoking ends access for scans but keeps the project.
    assert user_client.delete("/api/github/connection").status_code == 204
    pid = project.json()["id"]
    scan = user_client.post(f"/api/projects/{pid}/scans", json={"analysers": ["STATIC"]})
    assert scan.status_code == 409
    assert user_client.get(f"/api/projects/{pid}").status_code == 200


def test_workflow_d_local_repository_to_project(user_client, db):
    """ATC-102."""
    bad = upload(user_client, name="broken", data=b"not a zip")
    assert bad.status_code == 422 and bad.json()["detail"]["code"] == "archive_rejected"
    assert count(db, LocalRepository) == 0

    created = upload(user_client, data=GOOD)
    assert created.status_code == 201, created.text
    repo = created.json()
    assert (repo["latest_version"], repo["current"]["python_file_count"]) == (1, 1)

    listed = user_client.get("/api/local-repositories").json()
    assert [r["name"] for r in listed] == ["legacy-billing"]

    project = user_client.post(
        "/api/projects",
        json={"name": "billing", "source_type": "LOCAL", "local_repository_id": repo["id"]},
    )
    assert project.status_code == 201, project.text
    assert project.json()["local_repository_name"] == "legacy-billing"

    linked = user_client.delete(f"/api/local-repositories/{repo['id']}")
    assert linked.status_code == 409  # E3.26
    version = user_client.post(
        f"/api/local-repositories/{repo['id']}/versions",
        files={"file": ("r.zip", GOOD, "application/zip")},
    )
    assert version.status_code == 201 and version.json()["latest_version"] == 2


def test_workflow_e_llm_credentials(user_client, fake, db):
    first, second = "AIza-first-key-AAAA", "AIza-second-key-BBBB"
    saved = add_key(user_client, "GEMINI", first)
    assert saved.status_code == 200 and first not in saved.text
    assert add_key(user_client, "GEMINI", second).status_code == 200

    listing = user_client.get("/api/me/llm-providers")
    gemini = listing.json()["providers"][0]
    assert (gemini["status"], gemini["key_last_four"]) == ("VERIFIED", "BBBB")
    assert first not in listing.text and second not in listing.text

    # Module 4 reads the current key through the credential service only.
    user_id = db.scalar(select(User.id))
    key = provider_keys.usable_key(UnitOfWork(db), user_id, "GEMINI")
    assert provider_keys.api_key_for(UnitOfWork(db), key) == second
    assert second.encode() not in key.encrypted_key

    assert user_client.delete("/api/me/llm-providers/GEMINI").status_code == 200
    assert count(db, ProviderKey) == 0
    assert provider_keys.default_provider(UnitOfWork(db), user_id) is None


def test_workflow_f_account_deletion_cleans_up(user_client, gh, fake, db):
    """ATC-103."""
    connect(user_client)
    repo_id = upload(user_client, data=GOOD).json()["id"]
    user_client.post(
        "/api/projects",
        json={"name": "billing", "source_type": "LOCAL", "local_repository_id": repo_id},
    )
    add_key(user_client)
    started = user_client.post("/api/uploads", json={"filename": "r.zip", "size_bytes": 10})
    user_client.put(f"/api/uploads/{started.json()['upload_id']}/parts/0", content=b"part")
    user_id = db.scalar(select(User.id))
    store = get_store(UnitOfWork(db))
    assert store.keys(f"local/{user_id}/") and store.keys(f"uploads/{user_id}/")

    assert user_client.post("/api/me/delete", json={"password": "Wrong1234"}).status_code == 400
    assert count(db, User) == 1
    assert user_client.post("/api/me/delete", json={"password": PASSWORD}).status_code == 204

    for model in (
        User,
        UserSession,
        GitHubConnection,
        LocalRepository,
        RepositoryVersion,
        Project,
        ProviderKey,
        PasswordResetToken,
    ):
        assert count(db, model) == 0, model.__name__
    assert get_store(UnitOfWork(db)).keys(f"local/{user_id}/") == []
    assert get_store(UnitOfWork(db)).keys(f"uploads/{user_id}/") == []
    assert user_client.get("/api/me").status_code == 401
    assert login(user_client).status_code == 401
    assert register(user_client).status_code == 201  # the email is free again


# ------------------------------------------------------------------ cross-user (SEC-1)


def two_users() -> tuple[TestClient, TestClient]:
    a, b = TestClient(create_app()), TestClient(create_app())
    register(a, "a@example.com")
    login(a, "a@example.com")
    register(b, "b@example.com")
    login(b, "b@example.com")
    return a, b


def test_no_user_can_reach_another_users_module1_resources(gh, fake, db):
    a, b = two_users()
    connect(a)
    repo_id = upload(a, data=GOOD).json()["id"]
    add_key(a, "GEMINI", "AIza-owner-key-AAAA")
    started = a.post("/api/uploads", json={"filename": "r.zip", "size_bytes": len(GOOD)})
    upload_id = started.json()["upload_id"]
    assert a.put(f"/api/uploads/{upload_id}/parts/0", content=GOOD).status_code == 204

    # Profile and settings: B only ever sees and changes B.
    assert b.get("/api/me").json()["email"] == "b@example.com"
    b.put("/api/me/settings", json={"theme": "DARK", "default_findings_filters": {}})
    assert a.get("/api/me").json()["theme"] != "DARK"

    # GitHub: B has no connection and no repositories through A's installation.
    assert b.get("/api/github/connection").json()["connected"] is False
    assert b.get("/api/github/repositories").status_code == 409
    assert b.delete("/api/github/connection").status_code == 204
    assert a.get("/api/github/connection").json()["connected"] is True

    # Local repositories: not listed, not updatable, not deletable, not usable for a project.
    assert b.get("/api/local-repositories").json() == []
    files = {"file": ("r.zip", GOOD, "application/zip")}
    assert b.post(f"/api/local-repositories/{repo_id}/versions", files=files).status_code == 404
    assert b.delete(f"/api/local-repositories/{repo_id}").status_code == 404
    handoff = b.post(
        "/api/projects",
        json={"name": "x", "source_type": "LOCAL", "local_repository_id": repo_id},
    )
    assert handoff.status_code in (404, 422)

    # Uploads in parts: A's upload ID means nothing to B. B's part lands in B's own space
    # and doesn't touch A's parts.
    assert b.put(f"/api/uploads/{upload_id}/parts/0", content=b"x").status_code == 204
    stolen = b.post("/api/local-repositories", data={"name": "stolen", "upload_id": upload_id})
    assert stolen.status_code == 422
    assert b.get("/api/local-repositories").json() == []

    # Provider keys: B can't see, remove or default A's key.
    providers = b.get("/api/me/llm-providers")
    assert providers.json()["providers"][0]["status"] == "NOT_CONFIGURED"
    assert "AAAA" not in providers.text
    assert b.delete("/api/me/llm-providers/GEMINI").status_code == 404
    assert b.put("/api/me/llm-providers/default", json={"provider": "GEMINI"}).status_code == 422

    # A's resources are unchanged, and A's upload still completes.
    assert a.get("/api/local-repositories").json()[0]["latest_version"] == 1
    assert a.get("/api/me/llm-providers").json()["default_provider"] == "GEMINI"
    done = a.post("/api/local-repositories", data={"name": "second", "upload_id": upload_id})
    assert done.status_code == 201, done.text


# ------------------------------------------------------------------ defects found in Phase 9


def test_parts_under_many_upload_ids_count_against_one_limit(user_client, monkeypatch, db):
    """Defect: the 50 MB limit was checked per upload ID, so a user could keep storing parts
    under new IDs without starting an upload. Pending parts now share one per-user limit."""
    from app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "upload_max_bytes", 300)
    assert user_client.put("/api/uploads/first-id/parts/0", content=b"x" * 200).status_code == 204
    over = user_client.put("/api/uploads/second-id/parts/0", content=b"x" * 200)
    assert over.status_code == 422 and over.json()["detail"]["code"] == "archive_rejected"
    user_id = db.scalar(select(User.id))
    assert get_store(UnitOfWork(db)).keys(f"uploads/{user_id}/") == []
    # Re-sending the same part still replaces it rather than counting twice.
    assert user_client.put("/api/uploads/third-id/parts/0", content=b"x" * 200).status_code == 204
    assert user_client.put("/api/uploads/third-id/parts/0", content=b"x" * 250).status_code == 204


# ------------------------------------------------------- Phase 10 security and reliability


def test_unexpected_errors_reveal_nothing(user_client, monkeypatch):
    def boom(*args, **kwargs):
        raise RuntimeError("internal detail sk-secret-123 /srv/app/x.py")

    monkeypatch.setattr(provider_keys, "overview", boom)
    client = TestClient(user_client.app, raise_server_exceptions=False, cookies=user_client.cookies)
    response = client.get("/api/me/llm-providers")
    assert response.status_code == 500
    assert "sk-secret" not in response.text and "Traceback" not in response.text
    assert "/srv/app" not in response.text


def test_reset_link_is_not_logged_in_production(client, monkeypatch, caplog):
    from app.core.config import get_settings

    settings = get_settings()
    monkeypatch.setattr(settings, "environment", "production")
    monkeypatch.setattr(settings, "smtp_host", "")
    register(client)
    caplog.set_level("DEBUG")
    assert (
        client.post("/api/auth/forgot-password", json={"email": "sara@example.com"}).status_code
        == 202
    )
    assert "token=" not in caplog.text and "reset-password" not in caplog.text


def test_storage_failure_during_upload_leaves_nothing_behind(user_client, monkeypatch, db):
    store_cls = type(get_store(UnitOfWork(db)))

    def fail(self, key, path):
        raise OSError("disk full")

    monkeypatch.setattr(store_cls, "put", fail)
    client = TestClient(user_client.app, raise_server_exceptions=False, cookies=user_client.cookies)
    response = upload(client, data=GOOD)
    assert response.status_code == 500
    assert "disk full" not in response.text
    assert count(db, LocalRepository) == 0 and count(db, RepositoryVersion) == 0
