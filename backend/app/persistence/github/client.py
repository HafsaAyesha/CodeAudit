"""GitHub App client (Repository Integration, SI-1).

CodeAudit authenticates as the GitHub App with a short-lived JWT, exchanges it for an
installation access token, and calls the REST API with that token. Only repositories granted
to the user's installation are reachable.
"""

import logging
import re
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import quote

import httpx
import jwt

from app.core.config import get_settings

API_VERSION = "2026-03-10"  # SI-1.1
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
    """A GitHub call failed. `auth_failed` means the installation is no longer usable.

    `temporary` marks failures worth trying again later (rate limit, GitHub 5xx, network).
    It is an internal classification for retries (M6 Phase 5), not an SDS concept.
    """

    def __init__(
        self,
        message: str,
        status: int | None = None,
        auth_failed: bool = False,
        temporary: bool = False,
    ):
        super().__init__(message)
        self.status = status
        self.auth_failed = auth_failed
        self.temporary = temporary


class GitHubNotConfigured(GitHubError):
    pass


class RepositoryNotAccessible(GitHubError):
    """The repository isn't granted to the installation (or no longer is). The installation
    itself still works, so the connection stays valid."""

    def __init__(self) -> None:
        super().__init__("This repository isn't accessible through your GitHub connection.", 404)


@dataclass
class Installation:
    id: int
    account_login: str
    account_type: str  # USER | ORGANIZATION


class _RedactUrlTokens(logging.Filter):
    """SEC-3: httpx logs each request URL at INFO. GitHub's zipball download redirects to
    codeload.github.com with a short-lived token in the query string, so token values are
    replaced before the line reaches any log handler."""

    _TOKEN = re.compile(r"([?&](?:token|access_token|client_secret)=)[^&\s\"']+")

    def filter(self, record: logging.LogRecord) -> bool:
        message = record.getMessage()
        redacted = self._TOKEN.sub(r"\1[redacted]", message)
        if redacted != message:
            record.msg, record.args = redacted, None
        return True


logging.getLogger("httpx").addFilter(_RedactUrlTokens())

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


def _check(response: httpx.Response, what: str, installation: bool = False) -> Any:
    """`installation` marks calls about the installation itself: a 403 or 404 there means the
    App was uninstalled or suspended (E3.16). Elsewhere a 403 or 404 concerns one repository
    or object only, so it doesn't end the connection; a 401 always does."""
    if response.status_code in (401, 403, 404):
        remaining = response.headers.get("x-ratelimit-remaining")
        if response.status_code == 403 and remaining == "0":
            raise GitHubError("GitHub rate limit reached. Try again later.", 403, temporary=True)
        raise GitHubError(
            f"GitHub refused access while trying to {what}.",
            response.status_code,
            auth_failed=installation or response.status_code == 401,
        )
    if response.status_code == 429:
        raise GitHubError("GitHub rate limit reached. Try again later.", 429, temporary=True)
    if response.status_code >= 400:
        raise GitHubError(
            f"GitHub could not {what} (HTTP {response.status_code}).",
            502,
            temporary=response.status_code >= 500,
        )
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
        data = _check(
            client.get(f"/app/installations/{installation_id}"),
            "read the installation",
            installation=True,
        )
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
            installation=True,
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
    try:
        return _list_repositories(token)
    except httpx.TransportError:
        # No original text or chained traceback: an httpx error can hold a URL, and a URL
        # can hold a token.
        raise GitHubError(
            "GitHub could not be reached while listing repositories.", 503, temporary=True
        ) from None


def _list_repositories(token: str) -> list[Repo]:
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


def ensure_repository(installation_id: int, full_name: str, repo_id: int | None = None) -> Repo:
    """The repository, if the installation grants it now; otherwise RepositoryNotAccessible.

    An installation token can also read any public repository, so a successful GitHub call
    alone doesn't prove access. Checked against the installation's own list on every
    operation, never against what the browser showed or a cached list.
    """
    wanted = full_name.lower()
    for repo in list_repositories(installation_id):
        if (repo.id == repo_id) if repo_id is not None else (repo.full_name.lower() == wanted):
            return repo
    raise RepositoryNotAccessible()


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


# ---------------------------------------------------------------- diff-aware scans (FR6.11 to 6.13)


@dataclass
class PullRequest:
    number: int
    title: str
    state: str
    author: str | None
    head_ref: str
    head_sha: str
    base_ref: str
    base_sha: str
    updated_at: str | None


def _pull(p: dict) -> PullRequest:
    return PullRequest(
        number=int(p["number"]),
        title=p.get("title") or "",
        state=p.get("state") or "open",
        author=(p.get("user") or {}).get("login"),
        head_ref=p["head"]["ref"],
        head_sha=p["head"]["sha"],
        base_ref=p["base"]["ref"],
        base_sha=p["base"]["sha"],
        updated_at=p.get("updated_at"),
    )


def _not_found(response: httpx.Response, message: str) -> None:
    """A 404 on a ref or PR means it does not exist; it says nothing about the installation."""
    if response.status_code in (404, 422):
        raise GitHubError(message, 404)


def list_pull_requests(installation_id: int, full_name: str, base: str) -> list[PullRequest]:
    token = installation_token(installation_id)
    pulls: list[PullRequest] = []
    with _client(token) as client:
        page = 1
        while True:
            data = _check(
                client.get(
                    f"/repos/{full_name}/pulls",
                    params={"state": "open", "base": base, "per_page": 100, "page": page},
                ),
                "list pull requests",
            )
            pulls.extend(_pull(p) for p in data)
            if len(data) < 100 or page >= 5:
                return pulls
            page += 1


def get_pull_request(installation_id: int, full_name: str, number: int) -> PullRequest:
    token = installation_token(installation_id)
    with _client(token) as client:
        r = client.get(f"/repos/{full_name}/pulls/{number}")
        _not_found(r, f"Pull Request #{number} was not found.")
        return _pull(_check(r, "read the pull request"))


def resolve_ref(installation_id: int, full_name: str, ref: str) -> str:
    """The commit SHA a branch name or commit points to."""
    token = installation_token(installation_id)
    with _client(token) as client:
        r = client.get(f"/repos/{full_name}/commits/{ref}")
        _not_found(r, f"{ref} was not found in the repository.")
        return _check(r, "read the revision")["sha"]


@dataclass
class ChangedFile:
    path: str
    status: str  # added | modified | renamed | removed | ...
    added_lines: set[int]  # head-side lines added or changed by the diff


def added_lines(patch: str | None) -> set[int]:
    """Head-side line numbers that a unified-diff patch adds."""
    lines: set[int] = set()
    if not patch:
        return lines
    current = 0
    for line in patch.splitlines():
        if line.startswith("@@"):
            try:
                new = line.split("+", 1)[1].split(" ", 1)[0]
                current = int(new.split(",")[0])
            except (IndexError, ValueError):
                current = 0
            continue
        if line.startswith("+"):
            lines.add(current)
            current += 1
        elif line.startswith("-") or line.startswith("\\"):
            continue
        else:
            current += 1
    return lines


def compare(installation_id: int, full_name: str, base: str, head: str) -> list[ChangedFile]:
    """Files changed between the merge base of base and head, and head (three-dot compare)."""
    token = installation_token(installation_id)
    files: list[ChangedFile] = []
    with _client(token) as client:
        page = 1
        while True:
            r = client.get(
                f"/repos/{full_name}/compare/{base}...{head}",
                params={"per_page": 100, "page": page},
            )
            _not_found(r, "The revisions could not be compared.")
            data = _check(r, "compare revisions")
            batch = data.get("files") or []
            files.extend(
                ChangedFile(f["filename"], f.get("status", "modified"), added_lines(f.get("patch")))
                for f in batch
            )
            if len(batch) < 100 or page >= 10:
                return files
            page += 1


@dataclass
class PostedReview:
    """What GitHub created for one round of PR comments.

    `comment_ids` lines up with the inline comments that were sent; an entry is None when the
    created comment could not be matched. When GitHub rejected the inline positions, everything
    went into one plain PR comment instead and only `issue_comment_id` is set."""

    review_id: int | None = None
    comment_ids: list[int | None] = field(default_factory=list)
    issue_comment_id: int | None = None


def _review_comment_ids(
    client: httpx.Client, full_name: str, number: int, review_id: int, comments: list[dict]
) -> list[int | None]:
    """Match the review's created comments to the ones sent, by path, line and body."""
    r = client.get(
        f"/repos/{full_name}/pulls/{number}/reviews/{review_id}/comments",
        params={"per_page": 100},
    )
    if r.status_code != 200:
        return [None] * len(comments)
    created = list(r.json())
    ids: list[int | None] = []
    for c in comments:
        match = next(
            (
                x
                for x in created
                if x.get("path") == c["path"]
                and c["line"] in (x.get("line"), x.get("original_line"))
                and x.get("body") == c["body"]
            ),
            None,
        )
        if match is not None:
            created.remove(match)
        ids.append(match["id"] if match else None)
    return ids


def post_review(
    installation_id: int,
    full_name: str,
    number: int,
    commit_sha: str,
    body: str,
    comments: list[dict],
) -> PostedReview:
    """One review with inline comments; falls back to a plain PR comment if GitHub rejects
    the inline positions (for example after the PR moved on)."""
    token = installation_token(installation_id)
    with _client(token) as client:
        r = client.post(
            f"/repos/{full_name}/pulls/{number}/reviews",
            json={"commit_id": commit_sha, "event": "COMMENT", "body": body, "comments": comments},
        )
        if r.status_code == 422 and comments:
            extra = "\n".join(
                f"- `{c['path']}:{c['line']}` {c['body'].splitlines()[0]}" for c in comments
            )
            r = client.post(
                f"/repos/{full_name}/issues/{number}/comments",
                json={"body": f"{body}\n\n{extra}"},
            )
            return PostedReview(issue_comment_id=_check(r, "post pull request comments")["id"])
        review_id = _check(r, "post pull request comments")["id"]
        ids = (
            _review_comment_ids(client, full_name, number, review_id, comments) if comments else []
        )
        return PostedReview(review_id=review_id, comment_ids=ids)


# ---------------------------------------------------------------- fix delivery (FR9.15, FR9.16)


def _write_check(response: httpx.Response, what: str) -> Any:
    """Like _check, but a 403 on a write means missing permission, not a lost installation."""
    if response.status_code == 403 and response.headers.get("x-ratelimit-remaining") != "0":
        raise GitHubError(
            f"CodeAudit's GitHub App is not allowed to {what}. Check that it has Contents and "
            "Pull requests write access.",
            403,
        )
    if response.status_code == 422:
        try:
            message = response.json().get("message") or ""
        except ValueError:
            message = ""
        raise GitHubError(f"GitHub could not {what}: {message or 'invalid request'}.", 422)
    return _check(response, what)


def branch_exists(installation_id: int, full_name: str, branch: str) -> bool:
    token = installation_token(installation_id)
    with _client(token) as client:
        r = client.get(f"/repos/{full_name}/branches/{quote(branch, safe='')}")
    if r.status_code == 404:
        return False
    _check(r, "check the branch")
    return True


def file_at(installation_id: int, full_name: str, path: str, ref: str) -> str:
    """Text of one file at a commit."""
    token = installation_token(installation_id)
    with _client(token) as client:
        r = client.get(
            f"/repos/{full_name}/contents/{quote(path)}",
            params={"ref": ref},
            headers={"Accept": "application/vnd.github.raw+json"},
        )
    if r.status_code == 404:
        raise GitHubError(f"{path} was not found at the scanned commit.", 404)
    if r.status_code >= 400:
        _check(r, "read a file")
    return r.content.decode("utf-8-sig")


@dataclass
class CreatedPull:
    number: int
    url: str


def create_fix_pull_request(
    installation_id: int,
    full_name: str,
    base_sha: str,
    base_branch: str,
    branch: str,
    title: str,
    body: str,
    files: dict[str, str],
    message: str,
) -> CreatedPull:
    """Commit `files` on a new branch created from base_sha, then open a PR into base_branch.
    Never writes to an existing branch: creating the ref fails if it already exists."""
    token = installation_token(installation_id)
    with _client(token) as client:
        commit = _check(client.get(f"/repos/{full_name}/git/commits/{base_sha}"), "read the commit")
        tree = _write_check(
            client.post(
                f"/repos/{full_name}/git/trees",
                json={
                    "base_tree": commit["tree"]["sha"],
                    "tree": [
                        {"path": p, "mode": "100644", "type": "blob", "content": text}
                        for p, text in sorted(files.items())
                    ],
                },
            ),
            "create the commit",
        )
        new_commit = _write_check(
            client.post(
                f"/repos/{full_name}/git/commits",
                json={"message": message, "tree": tree["sha"], "parents": [base_sha]},
            ),
            "create the commit",
        )
        ref = client.post(
            f"/repos/{full_name}/git/refs",
            json={"ref": f"refs/heads/{branch}", "sha": new_commit["sha"]},
        )
        if ref.status_code == 422:
            raise GitHubError("Branch already exists.", 422)
        _write_check(ref, "create the branch")
        pull = _write_check(
            client.post(
                f"/repos/{full_name}/pulls",
                json={"title": title, "head": branch, "base": base_branch, "body": body},
            ),
            "open the pull request",
        )
    return CreatedPull(int(pull["number"]), pull["html_url"])
