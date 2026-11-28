"""GitHub App client (Repository Integration, SI-1).

CodeAudit authenticates as the GitHub App with a short-lived JWT, exchanges it for an
installation access token, and calls the REST API with that token. Only repositories granted
to the user's installation are reachable.
"""

import time
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import jwt

from app.core.config import get_settings

API_VERSION = "2022-11-28"
PERMISSIONS = [
    {"name": "Metadata", "access": "read", "reason": None},
    {"name": "Contents", "access": "read and write", "reason": "to create fix branches"},
    {
        "name": "Pull requests",
        "access": "read and write",
        "reason": "to post comments and open fix Pull Requests",
    },
]


class GitHubError(Exception):
    """A GitHub call failed. `auth_failed` means the installation is no longer usable."""

    def __init__(self, message: str, status: int | None = None, auth_failed: bool = False):
        super().__init__(message)
        self.status = status
        self.auth_failed = auth_failed


class GitHubNotConfigured(GitHubError):
    pass


@dataclass
class Installation:
    id: int
    account_login: str
    account_type: str  # USER | ORGANIZATION


# Tests replace this with an httpx.MockTransport.
_transport: httpx.BaseTransport | None = None


def set_transport(transport: httpx.BaseTransport | None) -> None:
    global _transport
    _transport = transport


def _client(token: str | None = None, base: str | None = None) -> httpx.Client:
    settings = get_settings()
    headers = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": API_VERSION}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return httpx.Client(
        base_url=base or settings.github_api_url,
        headers=headers,
        timeout=30,
        transport=_transport,
    )


def _check(response: httpx.Response, what: str) -> Any:
    if response.status_code in (401, 403, 404):
        remaining = response.headers.get("x-ratelimit-remaining")
        if response.status_code == 403 and remaining == "0":
            raise GitHubError("GitHub rate limit reached. Try again later.", 403)
        raise GitHubError(
            f"GitHub refused access while trying to {what}.",
            response.status_code,
            auth_failed=True,
        )
    if response.status_code == 429:
        raise GitHubError("GitHub rate limit reached. Try again later.", 429)
    if response.status_code >= 400:
        raise GitHubError(f"GitHub could not {what} (HTTP {response.status_code}).", 502)
    return response.json() if response.content else None


def app_jwt() -> str:
    settings = get_settings()
    if not settings.github_configured:
        raise GitHubNotConfigured("The CodeAudit GitHub App is not configured on this server.")
    now = int(time.time())
    payload = {"iat": now - 60, "exp": now + 9 * 60, "iss": settings.github_app_id}
    return jwt.encode(payload, settings.github_private_key_pem, algorithm="RS256")


def install_url(state: str) -> str:
    settings = get_settings()
    base = f"{settings.github_web_url}/apps/{settings.github_app_slug}"
    return f"{base}/installations/new?state={state}"


def authorize_url(state: str) -> str:
    settings = get_settings()
    return (
        f"{settings.github_web_url}/login/oauth/authorize?"
        f"client_id={settings.github_app_client_id}&state={state}"
    )


def installation_settings_url(installation: Installation | None, installation_id: int) -> str:
    settings = get_settings()
    if installation and installation.account_type == "ORGANIZATION":
        return (
            f"{settings.github_web_url}/organizations/{installation.account_login}"
            f"/settings/installations/{installation_id}"
        )
    return f"{settings.github_web_url}/settings/installations/{installation_id}"


def exchange_user_code(code: str) -> str:
    """OAuth code from the install redirect -> user access token (used once, never stored)."""
    settings = get_settings()
    with _client(base=settings.github_web_url) as client:
        response = client.post(
            "/login/oauth/access_token",
            data={
                "client_id": settings.github_app_client_id,
                "client_secret": settings.github_app_client_secret,
                "code": code,
            },
            headers={"Accept": "application/json"},
        )
    data = _check(response, "complete authorization") or {}
    token = data.get("access_token")
    if not token:
        raise GitHubError("GitHub authorization was not completed.", 400)
    return token


def user_installation_ids(user_token: str) -> set[int]:
    """Installations of this App that the authorizing GitHub user can access."""
    ids: set[int] = set()
    with _client(user_token) as client:
        page = 1
        while True:
            data = _check(
                client.get("/user/installations", params={"per_page": 100, "page": page}),
                "list your installations",
            )
            batch = data.get("installations", [])
            ids.update(int(i["id"]) for i in batch)
            if len(batch) < 100:
                return ids
            page += 1


def get_installation(installation_id: int) -> Installation:
    with _client(app_jwt()) as client:
        data = _check(client.get(f"/app/installations/{installation_id}"), "read the installation")
    account = data["account"]
    return Installation(
        id=int(data["id"]),
        account_login=account["login"],
        account_type="ORGANIZATION" if account.get("type") == "Organization" else "USER",
    )


def installation_token(installation_id: int) -> str:
    with _client(app_jwt()) as client:
        data = _check(
            client.post(f"/app/installations/{installation_id}/access_tokens"),
            "access the installation",
        )
    return data["token"]


@dataclass
class Repo:
    id: int
    full_name: str
    name: str
    private: bool
    default_branch: str
    updated_at: str | None


def list_repositories(installation_id: int) -> list[Repo]:
    token = installation_token(installation_id)
    repos: list[Repo] = []
    with _client(token) as client:
        page = 1
        while True:
            data = _check(
                client.get("/installation/repositories", params={"per_page": 100, "page": page}),
                "list repositories",
            )
            batch = data.get("repositories", [])
            repos.extend(
                Repo(
                    id=int(r["id"]),
                    full_name=r["full_name"],
                    name=r["name"],
                    private=bool(r["private"]),
                    default_branch=r.get("default_branch") or "main",
                    updated_at=r.get("pushed_at") or r.get("updated_at"),
                )
                for r in batch
            )
            if len(batch) < 100:
                break
            page += 1
    return sorted(repos, key=lambda r: r.updated_at or "", reverse=True)


def list_branches(installation_id: int, full_name: str) -> list[str]:
    token = installation_token(installation_id)
    branches: list[str] = []
    with _client(token) as client:
        page = 1
        while True:
            data = _check(
                client.get(f"/repos/{full_name}/branches", params={"per_page": 100, "page": page}),
                "list branches",
            )
            branches.extend(b["name"] for b in data)
            if len(data) < 100:
                return branches
            page += 1


def utcnow() -> datetime:
    return datetime.now(UTC)


def get_repository(installation_id: int, full_name: str) -> Repo:
    token = installation_token(installation_id)
    with _client(token) as client:
        r = _check(client.get(f"/repos/{full_name}"), "read the repository")
    return Repo(
        id=int(r["id"]),
        full_name=r["full_name"],
        name=r["name"],
        private=bool(r["private"]),
        default_branch=r.get("default_branch") or "main",
        updated_at=r.get("pushed_at") or r.get("updated_at"),
    )


def list_directories(installation_id: int, full_name: str, ref: str) -> list[str]:
    """All directory paths in the repository at ref (for the folder picker, FR5.3)."""
    token = installation_token(installation_id)
    with _client(token) as client:
        data = _check(
            client.get(f"/repos/{full_name}/git/trees/{ref}", params={"recursive": "1"}),
            "read the repository tree",
        )
    return sorted(e["path"] for e in data.get("tree", []) if e.get("type") == "tree")


def branch_head(installation_id: int, full_name: str, branch: str) -> str:
    token = installation_token(installation_id)
    with _client(token) as client:
        data = _check(client.get(f"/repos/{full_name}/commits/{branch}"), "read the branch")
    return data["sha"]


def download_zipball(
    installation_id: int, full_name: str, ref: str, dest: Path, max_bytes: int
) -> None:
    """Download the repository at ref as a ZIP (top-level folder "<owner>-<repo>-<sha>/")."""
    token = installation_token(installation_id)
    size = 0
    with (
        _client(token) as client,
        client.stream("GET", f"/repos/{full_name}/zipball/{ref}", follow_redirects=True) as r,
    ):
        if r.status_code >= 400:
            r.read()
            _check(r, "download the repository")
        with open(dest, "wb") as out:
            for chunk in r.iter_bytes(1024 * 1024):
                size += len(chunk)
                if size > max_bytes:
                    raise GitHubError("The repository download is larger than the size limit.")
                out.write(chunk)
