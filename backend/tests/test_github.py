from urllib.parse import parse_qs, urlparse

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from sqlalchemy import select

from app.core.config import get_settings
from app.models import GitHubConnection
from app.services import github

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
        self.calls: list[str] = []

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
                return httpx.Response(self.installation_status, json={"message": "Not Found"})
            if path.endswith("/access_tokens"):
                return httpx.Response(201, json={"token": "inst-token"})
            return httpx.Response(
                200, json={"id": 42, "account": {"login": "acme-labs", "type": "Organization"}}
            )
        if path == "/installation/repositories":
            assert auth == "Bearer inst-token"
            return httpx.Response(200, json={"repositories": REPOS})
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
    assert body["manage_url"] == (
        "https://github.com/organizations/acme-labs/settings/installations/42"
    )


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


def test_callback_without_session_goes_to_login(client, gh):
    response = client.get("/api/github/callback", params={"state": "x"}, follow_redirects=False)
    assert response.headers["location"].endswith("/login")
