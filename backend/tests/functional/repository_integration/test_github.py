"""GitHub App connection (M1/M6): FR3.7 to FR3.14, FR10.7, FR4.8 to FR4.10; MK3.2, MK4.2;
Activity 3.3, Sequence 3.14, State 3.25. The GitHub API is a fake (``FakeGitHub``).

Requirement -> tests. Tests without a file name are in this file. "Vitest" names a test in
frontend/tests/functional/repository_integration/github-tab.test.tsx unless another file is named.

FR3.7 permissions shown (the exact list is SI-1.4):
    test_not_connected_state_lists_permissions; test_permissions_match_the_app_declaration;
    test_permissions_are_exactly_those_of_si_1_4;
    Vitest "shows the requested permissions and Authorize when not connected".
FR3.8 authorization with a one-time state:
    test_callback_links_installation_after_verifying_user_access; test_state_is_single_use;
    test_callback_refuses_forged_state; test_state_from_another_user_is_refused;
    test_cancelled_authorization; test_install_waiting_for_owner_approval_links_nothing;
    test_callback_without_session_goes_to_login;
    test_callback_refuses_installation_the_user_cannot_access.
FR3.9 account and repository count:
    test_callback_links_installation_after_verifying_user_access;
    test_list_failure_after_install_still_saves_the_connection (count unknown);
    Vitest "shows the account, repository count, manage link and repositories when
    connected", "fills the count when the list loads after a failed connect list".
FR3.10 (a) link to manage access on GitHub:
    test_settings_link_for_user_and_organization;
    test_organization_installation_lists_repositories_and_settings_link;
    Vitest "shows the account, repository count, manage link and repositories when
    connected".
FR3.10 (b) access changes appear on the next refresh:
    test_access_change_on_github_shows_after_refresh.
FR3.11 revoke:
    test_revoke_unlinks; test_revoke_needs_no_github_call_and_keeps_projects;
    test_revoked_authorization_blocks_scans_and_keeps_projects;
    test_connection_belongs_to_its_user_only;
    Vitest "revokes only after confirmation and shows the not-connected state".
FR3.12 only accessible repositories:
    test_repository_list_shows_only_accessible_repositories;
    test_public_repository_not_granted_is_refused;
    test_removed_repository_blocks_its_project_only; test_list_repositories_and_branches.
FR3.13 search (GitHub and local lists):
    Vitest "filters repositories and says when nothing matches (E3.17)";
    Vitest local-repos-tab.test.tsx "filters by name and says when nothing matches (FR3.13)".
FR3.14 refresh:
    test_refresh_updates_count_and_time; test_refresh_after_a_failed_list_fills_the_count;
    test_refresh_network_error_is_a_github_error_not_a_500;
    Vitest "updates the list and the count on Refresh, and keeps the list when Refresh
    fails".
Sequence 3.14 list fails after install:
    test_list_failure_after_install_still_saves_the_connection;
    test_list_timeout_after_install_still_saves_the_connection;
    test_list_rate_limited_after_install_still_saves_the_connection;
    test_list_404_still_saves_the_connection;
    test_list_auth_failure_after_install_is_not_connected;
    test_installation_refused_saves_nothing;
    Vitest "shows the account, the list error and Refresh after a connect whose list
    failed".
FR10.7 / E3.16 installation refused:
    test_uninstalled_app_marks_connection_invalid; test_uninstalled_app_blocks_scans;
    test_diff_scans.py::
    test_installation_refused_while_scan_queued_fails_the_scan_and_changes_nothing;
    test_worker_checks_access_again (repository removed, not installation refused);
    Vitest "asks to authorize again when GitHub rejects access", "switches to Authorize
    when a refresh finds the App removed".
FR4.8 GitHub source needs a working connection:
    test_projects.py::test_github_project_requires_connection;
    test_projects.py::test_create_project_refused_when_connection_invalid_or_revoked;
    Vitest pages/project/projects.test.tsx "tells the user to connect GitHub first".
FR4.9 one accessible repository:
    test_projects.py::test_create_github_project;
    test_projects.py::test_create_project_offers_only_accessible_repositories;
    test_public_repository_not_granted_is_refused.
FR4.10 branches, default preselected:
    test_list_repositories_and_branches;
    Vitest pages/project/projects.test.tsx "preselects the repository's default branch".

State 3.25 (GitHub Connection) transition -> test:
    none -> Connected: test_state_none_to_connected
    Connected -> Invalid: test_state_connected_to_invalid_when_github_refuses_the_installation
    Invalid -> Connected: test_state_invalid_to_connected_after_authorizing_again
    Connected -> removed (revoke): test_state_connected_to_removed_on_revoke
    Invalid -> removed (revoke): test_state_invalid_to_removed_on_revoke
    Connected -> removed (account deletion): test_state_removed_on_account_deletion
        (cross-module: FR3.6, M1 with M6)
    Invalid -> removed (account deletion): test_state_invalid_removed_on_account_deletion
        (cross-module; SDS 3.4.1.4: "Revoking the authorization or deleting the account
        removes it", from either state)
"""

import base64
from urllib.parse import parse_qs, urlparse

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from sqlalchemy import select

from app.core.config import get_settings
from app.persistence.database.models import GitHubConnection
from app.persistence.github import client as github
from tests.outside_scope.integration.test_scans import analysers  # noqa: F401  (fixture)

KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
PEM = KEY.private_bytes(
    serialization.Encoding.PEM,
    serialization.PrivateFormat.PKCS8,
    serialization.NoEncryption(),
).decode()

REPOS = [
    {
        "id": 11,
        "full_name": "acme-labs/payments-service",
        "name": "payments-service",
        "private": True,
        "default_branch": "main",
        "pushed_at": "2026-11-27T10:00:00Z",
    },
    {
        "id": 12,
        "full_name": "acme-labs/shared-utils",
        "name": "shared-utils",
        "private": False,
        "default_branch": "develop",
        "pushed_at": "2026-11-20T10:00:00Z",
    },
]


class FakeGitHub:
    """Minimal GitHub API: one installation (42) that the authorizing user can access."""

    def __init__(self):
        self.user_installations = [42]
        self.installation_status = 200
        self.installation_headers: dict[str, str] = {}
        self.repos = list(REPOS)  # repositories the installation grants
        self.calls: list[str] = []
        # The list call's answer: None (the repositories), an HTTP status, or an exception.
        self.list_failure: int | Exception | None = None
        self.list_headers: dict[str, str] = {}
        # The installation's account: an organization (default) or a personal account.
        self.account = {"login": "acme-labs", "type": "Organization"}

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        self.calls.append(f"{request.method} {path}")
        auth = request.headers.get("authorization", "")
        if path == "/login/oauth/access_token":
            return httpx.Response(200, json={"access_token": "user-token"})
        if path == "/user/installations":
            assert auth == "Bearer user-token"
            return httpx.Response(
                200, json={"installations": [{"id": i} for i in self.user_installations]}
            )
        if path.startswith("/app/installations/"):
            claims = jwt.decode(auth.removeprefix("Bearer "), KEY.public_key(), ["RS256"])
            assert claims["iss"] == "1234"
            if self.installation_status != 200:
                return httpx.Response(
                    self.installation_status,
                    headers=self.installation_headers,
                    json={"message": "Not Found"},
                )
            if path.endswith("/access_tokens"):
                return httpx.Response(201, json={"token": "inst-token"})
            installation = int(path.split("/")[3])
            return httpx.Response(
                200,
                json={
                    "id": installation,
                    "account": self.account,
                },
            )
        if path == "/installation/repositories":
            assert auth == "Bearer inst-token"
            assert request.headers["x-github-api-version"] == "2026-03-10"  # SI-1.1
            if isinstance(self.list_failure, Exception):
                raise self.list_failure
            if self.list_failure is not None:
                return httpx.Response(
                    self.list_failure, headers=self.list_headers, json={"message": "failed"}
                )
            return httpx.Response(200, json={"repositories": self.repos})
        if path == "/repos/acme-labs/payments-service/branches":
            return httpx.Response(200, json=[{"name": "main"}, {"name": "feature/x"}])
        return httpx.Response(404)


@pytest.fixture
def gh(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "github_app_id", "1234")
    monkeypatch.setattr(settings, "github_app_slug", "codeaudit-app")
    monkeypatch.setattr(settings, "github_app_client_id", "Iv1.abc")
    monkeypatch.setattr(settings, "github_app_client_secret", "secret")
    monkeypatch.setattr(settings, "github_app_private_key", PEM.replace("\n", "\\n"))
    fake = FakeGitHub()
    github.set_transport(httpx.MockTransport(fake))
    yield fake
    github.set_transport(None)


def connect(client) -> httpx.Response:
    url = client.post("/api/github/connect").json()["url"]
    state = parse_qs(urlparse(url).query)["state"][0]
    return client.get(
        "/api/github/callback",
        params={"state": state, "code": "abc", "installation_id": 42, "setup_action": "install"},
        follow_redirects=False,
    )


def test_not_connected_state_lists_permissions(user_client, gh):
    body = user_client.get("/api/github/connection").json()
    assert body["configured"] is True and body["connected"] is False
    assert [p["name"] for p in body["permissions"]] == ["Metadata", "Contents", "Pull requests"]


def test_connect_redirects_to_app_install_page(user_client, gh):
    url = user_client.post("/api/github/connect").json()["url"]
    assert url.startswith("https://github.com/apps/codeaudit-app/installations/new?state=")


def test_callback_links_installation_after_verifying_user_access(user_client, gh, db):
    response = connect(user_client)
    assert response.status_code == 303
    assert response.headers["location"].endswith("/settings/github?connected=1")
    conn = db.scalar(select(GitHubConnection))
    assert (conn.installation_id, conn.account_login, conn.account_type, conn.status) == (
        42,
        "acme-labs",
        "ORGANIZATION",
        "CONNECTED",
    )
    assert conn.repository_count == 2
    body = user_client.get("/api/github/connection").json()
    assert body["manage_url"] == "https://github.com/apps/codeaudit-app/installations/select_target"


def test_callback_refuses_installation_the_user_cannot_access(user_client, gh, db):
    gh.user_installations = [99]
    response = connect(user_client)
    assert "error=" in response.headers["location"]
    assert db.scalar(select(GitHubConnection)) is None


def test_callback_refuses_forged_state(user_client, gh, db):
    user_client.post("/api/github/connect")
    response = user_client.get(
        "/api/github/callback",
        params={"state": "forged", "code": "abc", "installation_id": 42},
        follow_redirects=False,
    )
    assert "could+not+be+verified" in response.headers["location"]
    assert db.scalar(select(GitHubConnection)) is None


def test_cancelled_authorization(user_client, gh):
    url = user_client.post("/api/github/connect").json()["url"]
    state = parse_qs(urlparse(url).query)["state"][0]
    response = user_client.get(
        "/api/github/callback", params={"state": state}, follow_redirects=False
    )
    assert "was+not+completed" in response.headers["location"]


def test_list_repositories_and_branches(user_client, gh):
    connect(user_client)
    body = user_client.get("/api/github/repositories").json()
    assert [r["full_name"] for r in body["repositories"]] == [
        "acme-labs/payments-service",
        "acme-labs/shared-utils",
    ]
    assert body["repositories"][1]["default_branch"] == "develop"
    branches = user_client.get("/api/github/repositories/acme-labs/payments-service/branches")
    assert branches.json() == {"branches": ["main", "feature/x"]}


def test_uninstalled_app_marks_connection_invalid(user_client, gh, db):
    connect(user_client)
    gh.installation_status = 404
    response = user_client.get("/api/github/repositories")
    assert response.status_code == 409
    assert response.json()["detail"]["message"] == "GitHub authorization required."
    assert db.scalar(select(GitHubConnection)).status == "INVALID"
    assert user_client.get("/api/github/connection").json()["status"] == "INVALID"


def test_revoke_unlinks(user_client, gh):
    connect(user_client)
    assert user_client.delete("/api/github/connection").status_code == 204
    assert user_client.get("/api/github/connection").json()["connected"] is False
    assert user_client.get("/api/github/repositories").status_code == 409


def test_not_configured(user_client):
    assert user_client.get("/api/github/connection").json()["configured"] is False
    assert user_client.post("/api/github/connect").status_code == 503


def test_returning_from_changing_repository_access_on_github_is_not_an_error(user_client, gh, db):
    """FR3.10: after "Manage repository access", GitHub redirects back with only
    setup_action=update. Nothing is linked; the settings page reloads the list."""
    connect(user_client)
    before = db.scalar(select(GitHubConnection)).connected_at
    response = user_client.get(
        "/api/github/callback",
        params={"installation_id": 42, "setup_action": "update"},
        follow_redirects=False,
    )
    assert response.status_code == 303
    assert _query(response) == {"updated": ["1"]}
    db.expire_all()
    assert db.scalar(select(GitHubConnection)).connected_at == before


def test_returning_with_another_installation_links_it_only_after_oauth(user_client, gh, db):
    """Repositories chosen on a new installation (another account, or a reinstall) from
    GitHub's pages: the user is sent through OAuth with a fresh state, then it is linked."""
    connect(user_client)
    gh.user_installations = [42, 7]
    response = user_client.get(
        "/api/github/callback",
        params={"installation_id": 7, "setup_action": "install"},
        follow_redirects=False,
    )
    assert "/login/oauth/authorize" in response.headers["location"]
    db.expire_all()
    assert db.scalar(select(GitHubConnection)).installation_id == 42  # unchanged so far
    state = parse_qs(urlparse(response.headers["location"]).query)["state"][0]
    done = user_client.get(
        "/api/github/callback", params={"state": state, "code": "abc"}, follow_redirects=False
    )
    assert "connected=1" in done.headers["location"]
    db.expire_all()
    assert db.scalar(select(GitHubConnection)).installation_id == 7


def test_another_installation_the_user_cannot_access_is_not_linked(user_client, gh, db):
    connect(user_client)
    response = user_client.get(
        "/api/github/callback",
        params={"installation_id": 7, "setup_action": "update"},
        follow_redirects=False,
    )
    state = parse_qs(urlparse(response.headers["location"]).query)["state"][0]
    done = user_client.get(
        "/api/github/callback", params={"state": state, "code": "abc"}, follow_redirects=False
    )
    assert "not+available" in done.headers["location"]
    db.expire_all()
    assert db.scalar(select(GitHubConnection)).installation_id == 42


def test_callback_without_session_goes_to_login(client, gh):
    response = client.get("/api/github/callback", params={"state": "x"}, follow_redirects=False)
    assert response.headers["location"].endswith("/login")


# ------------------------------------------------------------------ Phase 5 additions


class PublicRepoGitHub(FakeGitHub):
    """Like GitHub, an installation token can also read public repositories it wasn't
    granted, so only the installation's own list proves access."""

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if request.url.path == "/repos/someone/public-lib/branches":
            return httpx.Response(200, json=[{"name": "main"}])
        if request.url.path == "/repos/someone/public-lib":
            return httpx.Response(
                200,
                json={
                    "id": 77,
                    "full_name": "someone/public-lib",
                    "name": "public-lib",
                    "private": False,
                    "default_branch": "main",
                },
            )
        return super().__call__(request)


@pytest.fixture
def gh_public(gh):
    fake = PublicRepoGitHub()
    github.set_transport(httpx.MockTransport(fake))
    return fake


def _github_project(client, full_name="acme-labs/payments-service"):
    return client.post(
        "/api/projects",
        json={
            "name": full_name.split("/")[1],
            "source_type": "GITHUB",
            "github_repo_full_name": full_name,
            "branch": "main",
        },
    )


def test_install_without_oauth_links_the_installation_github_named(user_client, gh, db):
    gh.user_installations = [7, 42]
    url = user_client.post("/api/github/connect").json()["url"]
    state = parse_qs(urlparse(url).query)["state"][0]
    first = user_client.get(
        "/api/github/callback",
        params={"state": state, "installation_id": 42, "setup_action": "install"},
        follow_redirects=False,
    )
    assert first.headers["location"].startswith("https://github.com/login/oauth/authorize?")
    second = user_client.get(
        "/api/github/callback", params={"state": state, "code": "abc"}, follow_redirects=False
    )
    assert second.headers["location"].endswith("?connected=1")
    assert db.scalar(select(GitHubConnection)).installation_id == 42  # not the other one, 7


def test_install_waiting_for_owner_approval_links_nothing(user_client, gh, db):
    url = user_client.post("/api/github/connect").json()["url"]
    state = parse_qs(urlparse(url).query)["state"][0]
    response = user_client.get(
        "/api/github/callback",
        params={"state": state, "code": "abc", "setup_action": "request"},
        follow_redirects=False,
    )
    assert "was+not+completed" in response.headers["location"]
    assert db.scalar(select(GitHubConnection)) is None


def test_state_from_another_user_is_refused(user_client, gh, db):
    from fastapi.testclient import TestClient

    from app.main import create_app
    from tests.conftest import login, register

    url = user_client.post("/api/github/connect").json()["url"]
    state = parse_qs(urlparse(url).query)["state"][0]
    other = TestClient(create_app())
    register(other, email="omar@example.com")
    login(other, email="omar@example.com")
    other.post("/api/github/connect")  # Omar's own state cookie
    response = other.get(
        "/api/github/callback",
        params={"state": state, "code": "abc", "installation_id": 42},
        follow_redirects=False,
    )
    assert "could+not+be+verified" in response.headers["location"]
    assert db.scalar(select(GitHubConnection)) is None


def test_connection_belongs_to_its_user_only(user_client, gh):
    from fastapi.testclient import TestClient

    from app.main import create_app
    from tests.conftest import login, register

    connect(user_client)
    other = TestClient(create_app())
    register(other, email="omar@example.com")
    login(other, email="omar@example.com")
    assert other.get("/api/github/connection").json()["connected"] is False
    assert other.get("/api/github/repositories").status_code == 409
    assert other.delete("/api/github/connection").status_code == 204
    assert user_client.get("/api/github/connection").json()["connected"] is True


def test_refresh_updates_count_and_time(user_client, gh, db):
    connect(user_client)
    db.execute(
        GitHubConnection.__table__.update().values(
            last_refreshed_at=github.utcnow().replace(year=2025)
        )
    )
    db.commit()
    gh.repos = REPOS[:1]  # access to one repository removed on GitHub (FR3.10)
    body = user_client.get("/api/github/repositories").json()
    assert [r["full_name"] for r in body["repositories"]] == ["acme-labs/payments-service"]
    connection = user_client.get("/api/github/connection").json()
    assert connection["repository_count"] == 1
    assert connection["last_refreshed_at"].startswith("2026")


def test_public_repository_not_granted_is_refused(user_client, gh_public):
    connect(user_client)
    branches = user_client.get("/api/github/repositories/someone/public-lib/branches")
    assert branches.status_code == 409
    assert branches.json()["detail"]["code"] == "repository_not_accessible"
    created = _github_project(user_client, "someone/public-lib")
    assert created.status_code == 409
    assert created.json()["detail"]["code"] == "repository_not_accessible"
    # One repository out of reach doesn't end the whole connection.
    assert user_client.get("/api/github/connection").json()["status"] == "CONNECTED"


def test_removed_repository_blocks_its_project_only(user_client, gh, analysers, db):
    connect(user_client)
    project_id = _github_project(user_client).json()["id"]
    gh.repos = REPOS[1:]  # payments-service removed from the installation on GitHub
    response = user_client.post(f"/api/projects/{project_id}/scans", json={"analysers": ["STATIC"]})
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "repository_not_accessible"
    assert user_client.get(f"/api/projects/{project_id}/folders").status_code == 409
    assert user_client.get(f"/api/projects/{project_id}/pull-requests").status_code == 409
    assert db.scalar(select(GitHubConnection)).status == "CONNECTED"
    assert user_client.get(f"/api/projects/{project_id}").status_code == 200  # history kept


def test_repository_level_404_keeps_the_connection(user_client, gh, db):
    connect(user_client)
    # A granted repository whose branch list is missing: GitHub answers 404.
    response = user_client.get("/api/github/repositories/acme-labs/shared-utils/branches")
    assert response.status_code == 502
    assert db.scalar(select(GitHubConnection)).status == "CONNECTED"


def test_revoked_authorization_blocks_scans_and_keeps_projects(user_client, gh, analysers):
    connect(user_client)
    project_id = _github_project(user_client).json()["id"]
    assert user_client.delete("/api/github/connection").status_code == 204
    response = user_client.post(f"/api/projects/{project_id}/scans", json={"analysers": ["STATIC"]})
    assert response.status_code == 409
    assert response.json()["detail"]["message"] == "GitHub authorization required."
    assert user_client.get(f"/api/projects/{project_id}").status_code == 200


def test_uninstalled_app_blocks_scans(user_client, gh, analysers, db):
    connect(user_client)
    project_id = _github_project(user_client).json()["id"]
    gh.installation_status = 404
    response = user_client.post(f"/api/projects/{project_id}/scans", json={"analysers": ["STATIC"]})
    assert response.status_code == 409 and response.json()["detail"]["code"] == "github_invalid"
    assert db.scalar(select(GitHubConnection)).status == "INVALID"


def test_worker_checks_access_again(user_client, gh, analysers, db):
    from app.business.services.analysis.snapshot import SnapshotError, prepare
    from app.business.transactions import UnitOfWork
    from app.persistence.repositories import projects as projects_repo

    connect(user_client)
    project_id = _github_project(user_client).json()["id"]
    gh.repos = []
    uow = UnitOfWork(db)
    project = projects_repo.get(uow, project_id)
    with pytest.raises(SnapshotError, match="isn't accessible"):
        prepare(uow, project)


def test_no_token_or_secret_reaches_the_browser_or_logs(user_client, gh, caplog):
    import logging

    caplog.set_level(logging.DEBUG)
    response = connect(user_client)
    pages = [
        response.headers.get("location", ""),
        user_client.get("/api/github/connection").text,
        user_client.get("/api/github/repositories").text,
    ]
    for secret in ("user-token", "inst-token", "secret", "PRIVATE KEY"):
        assert all(secret not in page for page in pages)
        assert secret not in caplog.text
    cookie = user_client.post("/api/github/connect").headers["set-cookie"]
    assert "HttpOnly" in cookie and "Path=/api/github" in cookie


def test_connection_requires_a_session(client):
    assert client.get("/api/github/connection").status_code == 401
    assert client.post("/api/github/connect").status_code == 401
    assert client.delete("/api/github/connection").status_code == 401


# ------------------------------------------- M6 Phase 2A: list failures after install


LIST_FAILED = (
    "GitHub is connected, but the repository list could not be loaded. Use Refresh to try again."
)


def _query(response) -> dict[str, list[str]]:
    return parse_qs(urlparse(response.headers["location"]).query)


def _connected_without_count(response, db) -> None:
    assert response.status_code == 303
    query = _query(response)
    assert query["connected"] == ["1"] and query["error"] == [LIST_FAILED]
    db.expire_all()
    conn = db.scalar(select(GitHubConnection))
    assert (conn.status, conn.installation_id, conn.account_login) == (
        "CONNECTED",
        42,
        "acme-labs",
    )
    assert conn.repository_count is None and conn.last_refreshed_at is None
    assert conn.connected_at is not None


def test_list_failure_after_install_still_saves_the_connection(user_client, gh, db):
    gh.list_failure = 503
    _connected_without_count(connect(user_client), db)
    body = user_client.get("/api/github/connection").json()
    assert body["connected"] is True and body["status"] == "CONNECTED"
    assert body["repository_count"] is None


def test_list_timeout_after_install_still_saves_the_connection(user_client, gh, db):
    gh.list_failure = httpx.ConnectTimeout("timed out")
    _connected_without_count(connect(user_client), db)


def test_list_rate_limited_after_install_still_saves_the_connection(user_client, gh, db):
    gh.list_failure = 403
    gh.list_headers = {"x-ratelimit-remaining": "0"}
    _connected_without_count(connect(user_client), db)


def test_list_404_still_saves_the_connection(user_client, gh, db):
    gh.list_failure = 404
    _connected_without_count(connect(user_client), db)


def test_refresh_after_a_failed_list_fills_the_count(user_client, gh, db):
    gh.list_failure = 503
    connect(user_client)
    gh.list_failure = None
    body = user_client.get("/api/github/repositories").json()
    assert [r["full_name"] for r in body["repositories"]] == [r["full_name"] for r in REPOS]
    db.expire_all()
    conn = db.scalar(select(GitHubConnection))
    assert conn.repository_count == 2 and conn.last_refreshed_at is not None
    assert user_client.get("/api/github/connection").json()["repository_count"] == 2


def test_refresh_network_error_is_a_github_error_not_a_500(user_client, gh, db):
    connect(user_client)
    gh.list_failure = httpx.ConnectError("connection reset")
    response = user_client.get("/api/github/repositories")
    assert response.status_code == 502
    assert response.json()["detail"]["message"] == (
        "GitHub could not be reached while listing repositories."
    )
    db.expire_all()
    assert db.scalar(select(GitHubConnection)).status == "CONNECTED"


def test_list_auth_failure_after_install_is_not_connected(user_client, gh, db):
    gh.list_failure = 401
    response = connect(user_client)
    query = _query(response)
    assert "connected" not in query
    assert query["error"] == ["GitHub refused access while trying to list repositories."]
    db.expire_all()
    conn = db.scalar(select(GitHubConnection))
    assert conn is None or conn.status == "INVALID"
    assert user_client.get("/api/github/connection").json()["status"] != "CONNECTED"


@pytest.mark.parametrize("status", [401, 404])
def test_installation_refused_saves_nothing(user_client, gh, db, status):
    """``get_installation`` fails (401: the App's own credentials refused; 404: the
    installation is gone). Nothing is saved, and the reason reaches the settings page."""
    gh.installation_status = status
    response = connect(user_client)
    query = _query(response)
    assert "connected" not in query
    assert query["error"] == ["GitHub refused access while trying to read the installation."]
    db.expire_all()
    assert db.scalar(select(GitHubConnection)) is None


# ------------------------------------------ M6 Phase 2B: requirement and state tests


def test_permissions_match_the_app_declaration(user_client, gh):
    """FR3.7: exactly the permissions the App declares, each with its access level."""
    body = user_client.get("/api/github/connection").json()
    assert body["permissions"] == github.PERMISSIONS
    for p in body["permissions"]:
        assert p["name"] and p["access"] in ("read", "read and write")


def test_state_is_single_use(user_client, gh, db):
    """FR3.8: the state is spent by the first callback; a replay links nothing new."""
    url = user_client.post("/api/github/connect").json()["url"]
    state = parse_qs(urlparse(url).query)["state"][0]
    params = {"state": state, "code": "abc", "installation_id": 42, "setup_action": "install"}
    first = user_client.get("/api/github/callback", params=params, follow_redirects=False)
    assert first.headers["location"].endswith("?connected=1")
    db.expire_all()
    before = db.scalar(select(GitHubConnection))
    gh.calls.clear()
    replay = user_client.get("/api/github/callback", params=params, follow_redirects=False)
    assert "could+not+be+verified" in replay.headers["location"]
    assert gh.calls == []  # refused before any GitHub call
    db.expire_all()
    after = db.scalar(select(GitHubConnection))
    assert (after.id, after.connected_at) == (before.id, before.connected_at)


@pytest.mark.parametrize(
    ("account_type", "expected"),
    [
        ("User", "https://github.com/apps/codeaudit-app/installations/select_target"),
        ("Organization", "https://github.com/apps/codeaudit-app/installations/select_target"),
    ],
)
def test_settings_link_for_user_and_organization(user_client, gh, account_type, expected):
    """FR3.10 (a): the link to manage repository access on GitHub. GitHub's picker for the
    App, since /settings/installations/<id> is a 404 for anyone but the installation's owner."""
    gh.account = {"login": "acme-labs", "type": account_type}
    connect(user_client)
    assert user_client.get("/api/github/connection").json()["manage_url"] == expected


def test_access_change_on_github_shows_after_refresh(user_client, gh, db):
    """FR3.10 (b): access changed on GitHub appears on the next refresh (no webhooks)."""
    connect(user_client)
    gh.repos = REPOS[:1]  # shared-utils removed from the installation on GitHub
    assert user_client.get("/api/github/connection").json()["repository_count"] == 2
    body = user_client.get("/api/github/repositories").json()
    assert [r["full_name"] for r in body["repositories"]] == ["acme-labs/payments-service"]
    assert user_client.get("/api/github/connection").json()["repository_count"] == 1


def test_repository_list_shows_only_accessible_repositories(user_client, gh):
    """FR3.12: right after connecting, the list is exactly the installation's repositories."""
    connect(user_client)
    body = user_client.get("/api/github/repositories").json()
    assert sorted(r["full_name"] for r in body["repositories"]) == sorted(
        r["full_name"] for r in REPOS
    )
    assert {r["id"] for r in body["repositories"]} == {11, 12}


def test_revoke_needs_no_github_call_and_keeps_projects(user_client, gh, db):
    """FR3.11: revoking an INVALID connection removes it without calling GitHub; projects
    keep their history."""
    connect(user_client)
    project_id = _github_project(user_client).json()["id"]
    gh.installation_status = 404
    user_client.get("/api/github/repositories")  # marks it INVALID
    db.expire_all()
    assert db.scalar(select(GitHubConnection)).status == "INVALID"
    gh.calls.clear()
    assert user_client.delete("/api/github/connection").status_code == 204
    assert gh.calls == []
    db.expire_all()
    assert db.scalar(select(GitHubConnection)) is None
    assert user_client.get(f"/api/projects/{project_id}").status_code == 200


def test_organization_installation_lists_repositories_and_settings_link(user_client, gh):
    connect(user_client)
    body = user_client.get("/api/github/connection").json()
    assert body["account_type"] == "ORGANIZATION" and body["account_login"] == "acme-labs"
    assert body["manage_url"].endswith("/installations/select_target")
    repos = user_client.get("/api/github/repositories").json()["repositories"]
    assert len(repos) == 2


# State 3.25 (GitHub Connection): one test per transition.


def _status(db) -> str | None:
    db.expire_all()
    rows = db.scalars(select(GitHubConnection)).all()
    assert len(rows) <= 1  # a user has at most one connection
    return rows[0].status if rows else None


def _invalidate(client, gh) -> None:
    gh.installation_status = 404  # the App was uninstalled on GitHub
    assert client.get("/api/github/repositories").status_code == 409
    gh.installation_status = 200


def test_state_none_to_connected(user_client, gh, db):
    assert _status(db) is None
    connect(user_client)
    assert _status(db) == "CONNECTED"


def test_state_connected_to_invalid_when_github_refuses_the_installation(user_client, gh, db):
    connect(user_client)
    _invalidate(user_client, gh)
    assert _status(db) == "INVALID"
    assert user_client.get("/api/github/connection").json()["status"] == "INVALID"


def test_state_invalid_to_connected_after_authorizing_again(user_client, gh, db):
    connect(user_client)
    _invalidate(user_client, gh)
    gh.repos = REPOS[:1]
    connect(user_client)
    assert _status(db) == "CONNECTED"
    db.expire_all()
    assert db.scalar(select(GitHubConnection)).repository_count == 1


def test_state_connected_to_removed_on_revoke(user_client, gh, db):
    connect(user_client)
    assert user_client.delete("/api/github/connection").status_code == 204
    assert _status(db) is None


def test_state_invalid_to_removed_on_revoke(user_client, gh, db):
    connect(user_client)
    _invalidate(user_client, gh)
    assert user_client.delete("/api/github/connection").status_code == 204
    assert _status(db) is None


def test_state_removed_on_account_deletion(user_client, gh, db):
    """Cross-module lifecycle (FR3.6, M1 with M6): deleting the account removes the
    connection."""
    connect(user_client)
    response = user_client.post("/api/me/delete", json={"password": "Secret123"})
    assert response.status_code == 204
    assert _status(db) is None


def test_state_invalid_removed_on_account_deletion(user_client, gh, db):
    """State 3.25: deleting the account removes the connection from Invalid too
    (cross-module: FR3.6, M1 with M6)."""
    connect(user_client)
    _invalidate(user_client, gh)
    assert _status(db) == "INVALID"
    response = user_client.post("/api/me/delete", json={"password": "Secret123"})
    assert response.status_code == 204
    assert _status(db) is None


def test_permissions_are_exactly_those_of_si_1_4():
    """FR3.7 says the exact permissions are under External Interfaces; SRS SI-1.4: "Metadata
    (read), Contents (read and write) and Pull requests (read and write)". This pins the
    declaration to the SRS, so an extra or widened permission fails here."""
    assert [(p["name"], p["access"]) for p in github.PERMISSIONS] == [
        ("Metadata", "read"),
        ("Contents", "read and write"),
        ("Pull requests", "read and write"),
    ]


# ------------------------------------------------------------------ M6 Phase 5A (FR10.6)


def test_secondary_limit_on_an_installation_call_keeps_the_connection_connected(
    user_client, gh, db
):
    """A secondary rate limit is not a refusal: before Phase 5A this 403 marked the
    connection Invalid."""
    connect(user_client)
    gh.installation_status = 403
    gh.installation_headers = {"retry-after": "1"}
    gh.calls.clear()
    response = user_client.get("/api/github/repositories")
    assert response.status_code == 502
    assert response.json()["detail"]["message"] == "GitHub rate limit reached. Try again later."
    assert gh.calls.count("POST /app/installations/42/access_tokens") == 2  # retried once
    db.expire_all()
    assert db.scalar(select(GitHubConnection)).status == "CONNECTED"
    assert user_client.get("/api/github/connection").json()["status"] == "CONNECTED"


# ------------------------------------------ Callback 500 fix (invalid App key, unexpected errors)


def test_quoted_or_escaped_private_key_still_signs(user_client, gh, monkeypatch):
    """Keys pasted into a hosting dashboard with their quotes or escaped newlines still work."""
    from app.core.config import get_settings

    monkeypatch.setattr(
        get_settings(), "github_app_private_key", '"' + PEM.replace("\n", "\\n") + '"\n'
    )
    response = connect(user_client)
    assert response.headers["location"].endswith("/settings/github?connected=1")


def test_connect_with_an_unreadable_private_key_is_refused_before_github(
    user_client, gh, monkeypatch, caplog
):
    from app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "github_app_private_key", "not a key")
    response = user_client.post("/api/github/connect")
    assert response.status_code == 503
    assert "GITHUB_APP_PRIVATE_KEY" in response.json()["detail"]["message"]
    assert "not a key" not in caplog.text


def test_callback_with_an_unreadable_private_key_redirects_with_a_message(
    user_client, gh, db, monkeypatch
):
    """The cause of the production 500: signing the App JWT raised InvalidKeyError."""
    from app.core.config import get_settings

    url = user_client.post("/api/github/connect").json()["url"]
    state = parse_qs(urlparse(url).query)["state"][0]
    monkeypatch.setattr(get_settings(), "github_app_private_key", "not a key")
    response = user_client.get(
        "/api/github/callback",
        params={"state": state, "code": "abc", "installation_id": 42, "setup_action": "update"},
        follow_redirects=False,
    )
    assert response.status_code == 303
    assert "GITHUB_APP_PRIVATE_KEY" in _query(response)["error"][0]
    assert db.scalar(select(GitHubConnection)) is None


def test_unexpected_callback_failure_is_a_message_not_a_500(
    user_client, gh, db, monkeypatch, caplog
):
    from app.business.services.repositories import github_connections as service

    def boom(*_args, **_kwargs):
        raise RuntimeError("database went away")

    monkeypatch.setattr(service.github_connections, "save", boom)
    response = connect(user_client)
    assert response.status_code == 303
    assert _query(response)["error"] == ["GitHub authorization could not be completed. Try again."]
    assert "GitHub callback failed" in caplog.text
    assert user_client.get("/api/github/connection").json()["connected"] is False


def test_update_after_changing_repository_access_links_the_installation(user_client, gh, db):
    """GitHub sends setup_action=update when an existing install's repositories change."""
    url = user_client.post("/api/github/connect").json()["url"]
    state = parse_qs(urlparse(url).query)["state"][0]
    response = user_client.get(
        "/api/github/callback",
        params={"state": state, "code": "abc", "installation_id": 42, "setup_action": "update"},
        follow_redirects=False,
    )
    assert response.headers["location"].endswith("/settings/github?connected=1")
    assert len(user_client.get("/api/github/repositories").json()["repositories"]) == 2


@pytest.mark.parametrize(
    "mangle",
    [
        lambda pem: pem.replace("\n", " "),  # newlines turned into spaces
        lambda pem: pem.replace("\n", ""),  # newlines lost
        lambda pem: pem.replace("\n", "\r\n"),  # Windows line ends
        lambda pem: base64.b64encode(pem.encode()).decode(),  # whole file base64-encoded
        lambda pem: "  '" + pem + "'  ",  # single quotes and padding
    ],
    ids=["spaces", "one-line", "crlf", "base64", "quoted"],
)
def test_private_key_pasted_in_common_mangled_forms_still_signs(
    user_client, gh, monkeypatch, mangle
):
    from app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "github_app_private_key", mangle(PEM))
    response = connect(user_client)
    assert response.headers["location"].endswith("/settings/github?connected=1")


def test_unreadable_key_log_describes_its_shape_without_content(
    user_client, gh, monkeypatch, caplog
):
    from app.core.config import get_settings

    secret = "SECRETKEYMATERIAL" * 5
    monkeypatch.setattr(
        get_settings(),
        "github_app_private_key",
        f"-----BEGIN RSA PRIVATE KEY-----\n{secret}\n-----END RSA PRIVATE KEY-----",
    )
    assert user_client.post("/api/github/connect").status_code == 503
    assert "RSA PRIVATE KEY block, 85 base64 characters" in caplog.text
    assert "SECRETKEY" not in caplog.text
