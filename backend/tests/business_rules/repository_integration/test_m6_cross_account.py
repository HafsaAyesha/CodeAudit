"""M6 Phase 1A: SEC-1 on every Module 6 route (SRS 2.0, Section 2.7).

Sara (the ``user_client``) owns a GitHub connection (installation 42), a GitHub project, a
local repository with v1, a local project and an unfinished upload in parts. Omar, a second
account, tries every M6 route with Sara's ids. Each test checks both sides: Omar gets no
access, and Sara's data is unchanged afterwards.

The codebase answers 404 for another user's resource, so ids aren't confirmed. Where the code
already answers 409 (no GitHub connection, repository not granted to the caller's own
installation) or 422 (an upload id is namespaced per user, so another user's upload looks
exactly like one that doesn't exist), that is accepted as long as nothing is read, changed or
linked. This covers the M6 routes' share of SEC-1 only, not the whole system.

Route -> test (new tests in this file unless a file is named)

- GET    /api/github/connection
    test_second_user_does_not_see_another_users_connection;
    test_github.py::test_connection_belongs_to_its_user_only
- POST   /api/github/connect
    test_second_user_connect_flow_is_isolated (state isolation, not resource access)
- GET    /api/github/callback
    test_github.py::test_state_from_another_user_is_refused
- GET    /api/github/repositories
    test_second_user_cannot_list_another_users_repositories;
    test_github.py::test_connection_belongs_to_its_user_only
- GET    /api/github/repositories/{owner}/{repo}/branches
    test_second_user_without_connection_cannot_list_branches;
    test_second_user_own_installation_cannot_list_another_users_branches
- DELETE /api/github/connection
    test_second_user_revoke_leaves_another_users_connection;
    test_github.py::test_connection_belongs_to_its_user_only
- GET    /api/local-repositories
    test_second_user_lists_no_local_repositories;
    test_local_repositories.py::test_users_cannot_see_or_touch_each_others_repositories
- POST   /api/local-repositories (with Sara's upload_id)
    test_second_user_cannot_complete_another_users_upload;
    test_local_repositories.py::test_parts_are_private_to_their_user
- POST   /api/local-repositories/{repo_id}/versions (file)
    test_second_user_cannot_add_a_version_to_another_users_repository
- POST   /api/local-repositories/{repo_id}/versions (Sara's upload_id)
    test_second_user_cannot_complete_another_users_upload_as_a_version
- DELETE /api/local-repositories/{repo_id}
    test_second_user_cannot_delete_another_users_repository
- POST   /api/uploads
    test_second_user_starting_an_upload_keeps_another_users_parts
- PUT    /api/uploads/{upload_id}/parts/{number}
    test_second_user_cannot_write_another_users_upload_parts
- GET    /api/projects/{project_id}/pull-requests
    test_second_user_cannot_list_another_users_pull_requests
- GET    /api/projects/{project_id}/folders
    test_second_user_cannot_list_another_users_folders
- Every id-taking route, guessed ids 1..5 and a random upload id
    test_second_user_guessed_ids_get_no_access
"""

import httpx
import jwt
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.business.transactions import UnitOfWork
from app.core.config import get_settings
from app.persistence.database.models import (
    GitHubConnection,
    LocalRepository,
    Project,
    RepositoryVersion,
)
from app.persistence.github import client as github
from app.persistence.storage.file_store import get_store, upload_prefix
from tests.conftest import login, register
from tests.functional.repository_integration.test_github import KEY
from tests.functional.repository_integration.test_github import gh as gh  # noqa: F401  (fixture)
from tests.functional.repository_integration.test_local_repositories import (
    GOOD,
    upload,
    upload_in_parts,
    zip_bytes,
)
from tests.outside_scope.integration.test_diff_scans import REPO, RepoGitHub, github_project

OMAR_INSTALLATION = 43
OMAR_REPOS = [
    {
        "id": 21,
        "full_name": "omar-dev/notes",
        "name": "notes",
        "private": True,
        "default_branch": "main",
        "pushed_at": "2026-11-25T10:00:00Z",
    }
]


class TwoInstallationsGitHub(RepoGitHub):
    """Sara's installation (42) grants acme-labs' repositories, as in the other tests.
    Omar's installation (43) grants only his own repository. GitHub refuses his token on
    Sara's private repository."""

    omar_token = "inst-token-43"

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        auth = request.headers.get("authorization", "")
        omar_app_path = f"/app/installations/{OMAR_INSTALLATION}"
        if path.startswith(omar_app_path):
            self.calls.append(f"{request.method} {path}")
            claims = jwt.decode(auth.removeprefix("Bearer "), KEY.public_key(), ["RS256"])
            assert claims["iss"] == "1234"
            if path.endswith("/access_tokens"):
                return httpx.Response(201, json={"token": self.omar_token})
            return httpx.Response(
                200,
                json={
                    "id": OMAR_INSTALLATION,
                    "account": {"login": "omar-dev", "type": "User"},
                },
            )
        if auth == f"Bearer {self.omar_token}":
            self.calls.append(f"omar {request.method} {path}")
            if path == "/installation/repositories":
                return httpx.Response(200, json={"repositories": OMAR_REPOS})
            return httpx.Response(404, json={"message": "Not Found"})
        return super().__call__(request)


@pytest.fixture
def gh2(gh):  # noqa: F811
    fake = TwoInstallationsGitHub()
    github.set_transport(httpx.MockTransport(fake))
    return fake


@pytest.fixture(params=["local", "database"])
def store_backend(request, monkeypatch, tmp_path):
    monkeypatch.setattr(get_settings(), "storage_backend", request.param)
    monkeypatch.setattr(get_settings(), "storage_dir", str(tmp_path / "store"))
    return request.param


@pytest.fixture
def sara(user_client, gh2, store_backend):
    """Everything Sara owns. Her user id is 1 (the tables restart their ids per test)."""
    github_project_id = github_project(user_client)
    local_repo_id = upload(user_client).json()["id"]
    local_project = user_client.post(
        "/api/projects",
        json={"name": "billing", "source_type": "LOCAL", "local_repository_id": local_repo_id},
    )
    assert local_project.status_code == 201, local_project.text
    upload_id = upload_in_parts(user_client, GOOD, part=100)
    return {
        "client": user_client,
        "user_id": 1,
        "github_project_id": github_project_id,
        "local_repo_id": local_repo_id,
        "local_project_id": local_project.json()["id"],
        "upload_id": upload_id,
    }


def second_user(app) -> TestClient:
    other = TestClient(app)
    register(other, email="omar@example.com")
    login(other, email="omar@example.com")
    return other


@pytest.fixture
def omar(sara):
    return second_user(sara["client"].app)


def connect_omar(omar: TestClient, fake: TwoInstallationsGitHub) -> None:
    """Omar links his own installation (43), through the normal flow."""
    fake.user_installations = [OMAR_INSTALLATION]
    url = omar.post("/api/github/connect").json()["url"]
    state = url.split("state=")[1].split("&")[0]
    response = omar.get(
        "/api/github/callback",
        params={
            "state": state,
            "code": "abc",
            "installation_id": OMAR_INSTALLATION,
            "setup_action": "install",
        },
        follow_redirects=False,
    )
    assert response.headers["location"].endswith("?connected=1"), response.headers["location"]


def sara_parts(db, sara) -> list[str]:
    db.expire_all()
    return get_store(UnitOfWork(db)).keys(upload_prefix(sara["user_id"], sara["upload_id"]))


def assert_sara_unchanged(db, sara) -> None:
    """Sara's connection, repository, version, projects and upload parts are as she left them."""
    db.expire_all()
    conn = db.scalar(select(GitHubConnection).where(GitHubConnection.user_id == sara["user_id"]))
    assert (conn.installation_id, conn.status, conn.account_login) == (
        42,
        "CONNECTED",
        "acme-labs",
    )
    repo = db.get(LocalRepository, sara["local_repo_id"])
    assert repo is not None and repo.user_id == sara["user_id"]
    versions = db.scalars(
        select(RepositoryVersion.version_number).where(
            RepositoryVersion.local_repository_id == sara["local_repo_id"]
        )
    ).all()
    assert versions == [1]
    for project_id in (sara["github_project_id"], sara["local_project_id"]):
        assert db.get(Project, project_id).user_id == sara["user_id"]
    assert len(sara_parts(db, sara)) == -(-len(GOOD) // 100)
    listing = sara["client"].get("/api/local-repositories").json()
    assert [(r["id"], r["latest_version"]) for r in listing] == [(sara["local_repo_id"], 1)]
    assert sara["client"].get("/api/github/connection").json()["connected"] is True


def no_sara_data(response: httpx.Response) -> None:
    text = response.text
    for secret in ("acme-labs", "payments-service", "shared-utils", "legacy-billing", "billing"):
        assert secret not in text, f"{secret!r} disclosed: {text}"


# ------------------------------------------------------------------------------ GitHub


def test_second_user_does_not_see_another_users_connection(sara, omar, db):
    response = omar.get("/api/github/connection")
    assert response.status_code == 200
    body = response.json()
    assert body["connected"] is False
    assert body.get("installation_id") is None and body.get("account_login") is None
    no_sara_data(response)
    assert_sara_unchanged(db, sara)


def test_second_user_connect_flow_is_isolated(sara, omar, gh2, db):
    """State isolation, not resource access: Omar's connect flow gets its own one-time state,
    which can't complete Sara's flow, and linking his own installation leaves Sara's
    connection as it was."""
    sara_url = sara["client"].post("/api/github/connect").json()["url"]
    omar_url = omar.post("/api/github/connect").json()["url"]
    assert sara_url.split("state=")[1] != omar_url.split("state=")[1]

    connect_omar(omar, gh2)
    db.expire_all()
    rows = db.execute(select(GitHubConnection.user_id, GitHubConnection.installation_id)).all()
    assert sorted(rows) == [(sara["user_id"], 42), (2, OMAR_INSTALLATION)]
    assert_sara_unchanged(db, sara)


def test_second_user_cannot_list_another_users_repositories(sara, omar, db):
    response = omar.get("/api/github/repositories")
    assert response.status_code == 409
    no_sara_data(response)
    assert_sara_unchanged(db, sara)


def test_second_user_without_connection_cannot_list_branches(sara, omar, gh2, db):
    gh2.calls.clear()
    response = omar.get(f"/api/github/repositories/{REPO}/branches")
    assert response.status_code in (404, 409)
    assert "branches" not in response.json()
    assert not any("/branches" in call for call in gh2.calls)
    assert_sara_unchanged(db, sara)


def test_second_user_own_installation_cannot_list_another_users_branches(sara, omar, gh2, db):
    """Omar's installation doesn't grant Sara's repository. The service checks the caller's
    own installation list before any branch call, and answers 409 repository_not_accessible
    (the existing contract for a repository the caller's installation doesn't grant)."""
    connect_omar(omar, gh2)
    gh2.calls.clear()
    response = omar.get(f"/api/github/repositories/{REPO}/branches")
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "repository_not_accessible"
    assert "main" not in response.text and "feature/x" not in response.text
    assert not any("/branches" in call for call in gh2.calls)
    assert omar.get("/api/github/connection").json()["status"] == "CONNECTED"
    assert_sara_unchanged(db, sara)


def test_second_user_revoke_leaves_another_users_connection(sara, omar, gh2, db):
    # Without a connection of his own: the existing contract is 204, and nothing is removed.
    assert omar.delete("/api/github/connection").status_code == 204
    assert_sara_unchanged(db, sara)
    # With his own connection: only his is removed.
    connect_omar(omar, gh2)
    assert omar.delete("/api/github/connection").status_code == 204
    db.expire_all()
    assert db.scalar(select(func.count()).select_from(GitHubConnection)) == 1
    assert_sara_unchanged(db, sara)


# ------------------------------------------------------------------- local repositories


def test_second_user_lists_no_local_repositories(sara, omar, db):
    response = omar.get("/api/local-repositories")
    assert response.status_code == 200 and response.json() == []
    assert_sara_unchanged(db, sara)


def test_second_user_cannot_add_a_version_to_another_users_repository(sara, omar, db):
    response = omar.post(
        f"/api/local-repositories/{sara['local_repo_id']}/versions",
        files={"file": ("v2.zip", zip_bytes({"app/x.py": b"x = 2\n"}), "application/zip")},
    )
    assert response.status_code == 404
    no_sara_data(response)
    assert_sara_unchanged(db, sara)


def test_second_user_cannot_delete_another_users_repository(sara, omar, db):
    response = omar.delete(f"/api/local-repositories/{sara['local_repo_id']}")
    assert response.status_code == 404
    assert_sara_unchanged(db, sara)


# ---------------------------------------------------------------------- uploads in parts


def test_second_user_cannot_write_another_users_upload_parts(sara, omar, db):
    """Upload ids are namespaced per user: Omar's request writes only into his own namespace
    (204, as for any upload id of his own) and can't reach Sara's parts. Sara's upload then
    completes with her original bytes."""
    before = sara_parts(db, sara)
    response = omar.put(
        f"/api/uploads/{sara['upload_id']}/parts/0",
        content=b"tampered",
        headers={"Content-Type": "application/octet-stream"},
    )
    assert response.status_code in (204, 404)
    assert sara_parts(db, sara) == before
    assert_sara_unchanged(db, sara)

    completed = sara["client"].post(
        "/api/local-repositories", data={"name": "from-parts", "upload_id": sara["upload_id"]}
    )
    assert completed.status_code == 201, completed.text
    assert completed.json()["current"]["archive_size_bytes"] == len(GOOD)


def test_second_user_starting_an_upload_keeps_another_users_parts(sara, omar, db):
    """Starting an upload discards only the caller's own unfinished parts."""
    before = sara_parts(db, sara)
    started = omar.post("/api/uploads", json={"filename": "r.zip", "size_bytes": 10})
    assert started.status_code == 201
    assert started.json()["upload_id"] != sara["upload_id"]
    assert sara_parts(db, sara) == before
    assert_sara_unchanged(db, sara)


def test_second_user_cannot_complete_another_users_upload(sara, omar, db):
    """Omar naming Sara's upload id gets the same answer as for an id that doesn't exist,
    so the id isn't confirmed; no repository is created and Sara's upload still completes."""
    stolen = omar.post(
        "/api/local-repositories", data={"name": "steal", "upload_id": sara["upload_id"]}
    )
    unknown = omar.post("/api/local-repositories", data={"name": "steal", "upload_id": "A" * 22})
    assert stolen.status_code == unknown.status_code
    assert stolen.status_code in (404, 422)
    assert stolen.json()["detail"] == unknown.json()["detail"]
    assert omar.get("/api/local-repositories").json() == []
    db.expire_all()
    assert db.scalar(select(func.count()).select_from(LocalRepository)) == 1
    assert_sara_unchanged(db, sara)

    completed = sara["client"].post(
        "/api/local-repositories", data={"name": "from-parts", "upload_id": sara["upload_id"]}
    )
    assert completed.status_code == 201, completed.text


def test_second_user_cannot_complete_another_users_upload_as_a_version(sara, omar, db):
    own = upload(omar, name="omar-repo").json()["id"]
    # Into Sara's repository.
    into_hers = omar.post(
        f"/api/local-repositories/{sara['local_repo_id']}/versions",
        data={"upload_id": sara["upload_id"]},
    )
    assert into_hers.status_code == 404
    # Into his own repository.
    into_his = omar.post(
        f"/api/local-repositories/{own}/versions", data={"upload_id": sara["upload_id"]}
    )
    assert into_his.status_code in (404, 422)
    no_sara_data(into_his)
    assert [r["latest_version"] for r in omar.get("/api/local-repositories").json()] == [1]
    assert_sara_unchanged(db, sara)


# --------------------------------------------------------------- project-level M6 routes


@pytest.mark.parametrize("with_connection", [False, True], ids=["no-connection", "own-connection"])
def test_second_user_cannot_list_another_users_pull_requests(sara, omar, gh2, db, with_connection):
    if with_connection:
        connect_omar(omar, gh2)
    gh2.calls.clear()
    response = omar.get(f"/api/projects/{sara['github_project_id']}/pull-requests")
    assert response.status_code == 404
    assert "Add refund endpoint" not in response.text
    no_sara_data(response)
    assert not any("/pulls" in call for call in gh2.calls)
    assert_sara_unchanged(db, sara)


@pytest.mark.parametrize("which", ["github_project_id", "local_project_id"])
@pytest.mark.parametrize("with_connection", [False, True], ids=["no-connection", "own-connection"])
def test_second_user_cannot_list_another_users_folders(sara, omar, gh2, db, which, with_connection):
    if with_connection:
        connect_omar(omar, gh2)
    gh2.calls.clear()
    response = omar.get(f"/api/projects/{sara[which]}/folders")
    assert response.status_code == 404
    assert response.json()["detail"]["message"] == "Project not found."
    assert not any("/git/trees" in call for call in gh2.calls)
    assert_sara_unchanged(db, sara)


# ------------------------------------------------------------------------ guessed ids


def test_second_user_guessed_ids_get_no_access(sara, omar, db):
    """Ids 1..5 include Sara's real ones. A nonexistent id may answer differently from
    another user's, but none returns or changes anything of hers."""
    attempts = []
    for i in range(1, 6):
        attempts += [
            omar.get(f"/api/projects/{i}/pull-requests"),
            omar.get(f"/api/projects/{i}/folders"),
            omar.delete(f"/api/local-repositories/{i}"),
            omar.post(
                f"/api/local-repositories/{i}/versions",
                files={"file": ("v.zip", GOOD, "application/zip")},
            ),
            omar.post(
                f"/api/local-repositories/{i}/versions", data={"upload_id": sara["upload_id"]}
            ),
        ]
    guessed_upload = "Zk3pQ9xV2mL7nR4tY8wB1c"
    attempts.append(
        omar.post("/api/local-repositories", data={"name": "guess", "upload_id": guessed_upload})
    )
    for response in attempts:
        assert response.status_code >= 400, (response.request.url, response.text)
        no_sara_data(response)
    assert omar.get("/api/local-repositories").json() == []
    assert_sara_unchanged(db, sara)
