"""GitHub App client (Repository Integration, SI-1).

CodeAudit authenticates as the GitHub App with a short-lived JWT, exchanges it for an
installation access token, and calls the REST API with that token. Only repositories granted
to the user's installation are reachable.
"""

import contextvars
import logging
import re
import time
from collections.abc import Iterator
from contextlib import contextmanager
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
        http_status: int | None = None,
    ):
        super().__init__(message)
        self.status = status
        self.auth_failed = auth_failed
        self.temporary = temporary
        self.http_status = http_status  # GitHub's own status code; None for network errors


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


RATE_LIMITED = "GitHub rate limit reached. Try again later."


def _github_message(response: httpx.Response) -> str:
    try:
        data = response.json()
    except ValueError:
        return ""
    return str(data.get("message") or "") if isinstance(data, dict) else ""


def classify(response: httpx.Response) -> str:
    """The kind of a GitHub response (FR10.6), following GitHub's "Rate limits for the REST
    API": rate limits are decided first, so a secondary limit is never taken for a refusal."""
    status = response.status_code
    if status < 400:
        return "ok"
    headers = response.headers
    if status in (403, 429):
        if headers.get("x-ratelimit-remaining") == "0":
            return "primary_limit"
        if headers.get("retry-after") is not None:
            return "secondary_limit"
        if "secondary rate limit" in _github_message(response).lower():
            return "secondary_limit"
        if status == 429:
            return "secondary_limit"
    if status == 401:
        return "auth"
    if status == 403:
        return "permission"
    if status >= 500:
        return "temporary"
    return "client_error"


def _check(response: httpx.Response, what: str, installation: bool = False) -> Any:
    """`installation` marks calls about the installation itself: a 403 or 404 there means the
    App was uninstalled or suspended (E3.16). Elsewhere a 403 or 404 concerns one repository
    or object only, so it doesn't end the connection; a 401 always does. A rate limit never
    ends the connection, whatever the call."""
    kind = classify(response)
    if kind == "ok":
        return response.json() if response.content else None
    status = response.status_code
    if kind in ("primary_limit", "secondary_limit"):
        raise GitHubError(RATE_LIMITED, status, temporary=True, http_status=status)
    if status in (401, 403, 404):
        raise GitHubError(
            f"GitHub refused access while trying to {what}.",
            status,
            auth_failed=installation or kind == "auth",
            http_status=status,
        )
    raise GitHubError(
        f"GitHub could not {what} (HTTP {status}).",
        502,
        temporary=kind == "temporary",
        http_status=status,
    )


# ---------------------------------------------------------------- retries (FR10.6, Table 2.20)
#
# "GitHub API Error or Rate Limit: retry once; stop if the job's execution limit would be
# passed; then fail with GitHub's message." Read calls retry once; write calls don't (Phase 5B).

# Tests replace these to run without real waiting.
_sleep = time.sleep
_now = time.monotonic
_epoch = time.time

REQUEST_TIMEOUT_SECONDS = 30
# Our safeguard, not an SRS number: a call made outside a job (an API request) may spend at
# most this long, waits included. A job's own deadline (FR12.7, 30 minutes) wins when set.
API_CALL_BUDGET_SECONDS = 60
SECONDARY_LIMIT_WAIT_SECONDS = 60  # GitHub: "wait at least one minute"
TEMPORARY_WAIT_SECONDS = 1

_deadline: contextvars.ContextVar[float | None] = contextvars.ContextVar(
    "github_deadline", default=None
)


@contextmanager
def deadline(at: float | None) -> Iterator[None]:
    """Jobs pass their absolute monotonic deadline; the retry helper never waits past it."""
    token = _deadline.set(at)
    try:
        yield
    finally:
        _deadline.reset(token)


def _end() -> float:
    at = _deadline.get()
    return at if at is not None else _now() + API_CALL_BUDGET_SECONDS


def _unreachable(what: str, message: str | None = None) -> GitHubError:
    # No original text or chained traceback: an httpx error can hold a URL, and a URL can hold
    # a token.
    return GitHubError(
        message or f"GitHub could not be reached while trying to {what}.", 503, temporary=True
    )


def _out_of_time(what: str) -> GitHubError:
    return GitHubError(
        f"GitHub did not answer in time while trying to {what}.", 503, temporary=True
    )


def _retry_wait(response: httpx.Response, kind: str) -> float | None:
    """Seconds to wait before the one retry, or None if this kind is never retried."""
    headers = response.headers
    reset = headers.get("x-ratelimit-reset")
    if kind == "primary_limit":
        if reset and reset.isdigit():
            return max(0.0, int(reset) - _epoch())
        return float(SECONDARY_LIMIT_WAIT_SECONDS)
    if kind == "secondary_limit":
        retry_after = headers.get("retry-after")
        if retry_after and retry_after.isdigit():
            return float(retry_after)
        if headers.get("x-ratelimit-remaining") == "0" and reset and reset.isdigit():
            return max(0.0, int(reset) - _epoch())
        return float(SECONDARY_LIMIT_WAIT_SECONDS)
    if kind == "temporary":
        return float(TEMPORARY_WAIT_SECONDS)
    return None


def _request(
    client: httpx.Client,
    method: str,
    url: str,
    *,
    what: str,
    retry: bool = True,
    unreachable: str | None = None,
    **kwargs: Any,
) -> httpx.Response:
    """Send one GitHub request; retry a rate limit, a 5xx or a network error once.

    Returns the last response, which the caller checks with _check (so a failure after the
    retry, or one not worth retrying, carries GitHub's message). Network errors become
    GitHubError. Neither the request nor the wait goes past the job deadline, or the 60-second
    budget outside a job."""
    end = _end()
    attempts = 2 if retry else 1
    for attempt in range(1, attempts + 1):
        remaining = end - _now()
        if remaining <= 0:
            raise _out_of_time(what)
        try:
            response = client.request(
                method, url, timeout=min(REQUEST_TIMEOUT_SECONDS, remaining), **kwargs
            )
        except httpx.TransportError:
            if attempt == attempts or _now() + TEMPORARY_WAIT_SECONDS > end:
                raise _unreachable(what, unreachable) from None
            _sleep(TEMPORARY_WAIT_SECONDS)
            continue
        wait = _retry_wait(response, classify(response))
        if wait is None or attempt == attempts or _now() + wait > end:
            return response
        response.close()
        _sleep(wait)
    raise AssertionError("unreachable")  # pragma: no cover


def _get(client: httpx.Client, url: str, what: str, **kwargs: Any) -> httpx.Response:
    return _request(client, "GET", url, what=what, **kwargs)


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
        # Never retried: the code is single-use, so a second try after an unclear failure
        # could not succeed.
        response = _request(
            client,
            "POST",
            "/login/oauth/access_token",
            what="complete authorization",
            retry=False,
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
            what = "list your installations"
            data = _check(
                _get(client, "/user/installations", what, params={"per_page": 100, "page": page}),
                what,
            )
            batch = data.get("installations", [])
            ids.update(int(i["id"]) for i in batch)
            if len(batch) < 100:
                return ids
            page += 1


def get_installation(installation_id: int) -> Installation:
    with _client(app_jwt()) as client:
        what = "read the installation"
        data = _check(
            _get(client, f"/app/installations/{installation_id}", what),
            what,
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
        what = "access the installation"
        # Minting a token twice is harmless, so this POST is retried like a read.
        data = _check(
            _request(
                client, "POST", f"/app/installations/{installation_id}/access_tokens", what=what
            ),
            what,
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
    return _list_repositories(installation_token(installation_id))


def _list_repositories(token: str) -> list[Repo]:
    repos: list[Repo] = []
    with _client(token) as client:
        page = 1
        while True:
            data = _check(
                _get(
                    client,
                    "/installation/repositories",
                    "list repositories",
                    unreachable="GitHub could not be reached while listing repositories.",
                    params={"per_page": 100, "page": page},
                ),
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
            url = f"/repos/{full_name}/branches"
            data = _check(
                _get(client, url, "list branches", params={"per_page": 100, "page": page}),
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
        what = "read the repository tree"
        data = _check(
            _get(client, f"/repos/{full_name}/git/trees/{ref}", what, params={"recursive": "1"}),
            what,
        )
    return sorted(e["path"] for e in data.get("tree", []) if e.get("type") == "tree")


def branch_head(installation_id: int, full_name: str, branch: str) -> str:
    token = installation_token(installation_id)
    with _client(token) as client:
        what = "read the branch"
        data = _check(_get(client, f"/repos/{full_name}/commits/{branch}", what), what)
    return data["sha"]


def download_zipball(
    installation_id: int, full_name: str, ref: str, dest: Path, max_bytes: int
) -> None:
    """Download the repository at ref as a ZIP (top-level folder "<owner>-<repo>-<sha>/").

    Retried once like a read, but only while nothing has been written: a failure after the
    first bytes reach ``dest`` deletes the partial file and fails, so a second response is
    never appended to a first."""
    token = installation_token(installation_id)
    what = "download the repository"
    end = _end()
    with _client(token) as client:
        for attempt in (1, 2):
            remaining = end - _now()
            if remaining <= 0:
                raise _out_of_time(what)
            written = False
            wait: float | None = None
            try:
                with client.stream(
                    "GET",
                    f"/repos/{full_name}/zipball/{ref}",
                    follow_redirects=True,
                    timeout=min(REQUEST_TIMEOUT_SECONDS, remaining),
                ) as r:
                    if r.status_code >= 400:
                        r.read()
                        wait = _retry_wait(r, classify(r))
                        if wait is None or attempt == 2 or _now() + wait > end:
                            _check(r, what)
                    else:
                        written = True
                        _write_stream(r, dest, max_bytes)
                        return
            except httpx.TransportError:
                _delete_partial(dest)
                if written or attempt == 2 or _now() + TEMPORARY_WAIT_SECONDS > end:
                    raise _unreachable(what) from None
                wait = TEMPORARY_WAIT_SECONDS
            assert wait is not None
            _sleep(wait)


def _write_stream(response: httpx.Response, dest: Path, max_bytes: int) -> None:
    size = 0
    try:
        with open(dest, "wb") as out:
            for chunk in response.iter_bytes(1024 * 1024):
                size += len(chunk)
                if size > max_bytes:
                    raise GitHubError("The repository download is larger than the size limit.")
                out.write(chunk)
    except BaseException:
        _delete_partial(dest)
        raise


def _delete_partial(dest: Path) -> None:
    dest.unlink(missing_ok=True)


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
                _get(
                    client,
                    f"/repos/{full_name}/pulls",
                    "list pull requests",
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
        r = _get(client, f"/repos/{full_name}/pulls/{number}", "read the pull request")
        _not_found(r, f"Pull Request #{number} was not found.")
        return _pull(_check(r, "read the pull request"))


def resolve_ref(installation_id: int, full_name: str, ref: str) -> str:
    """The commit SHA a branch name or commit points to."""
    token = installation_token(installation_id)
    with _client(token) as client:
        r = _get(client, f"/repos/{full_name}/commits/{ref}", "read the revision")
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
            r = _get(
                client,
                f"/repos/{full_name}/compare/{base}...{head}",
                "compare revisions",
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
    r = _get(
        client,
        f"/repos/{full_name}/pulls/{number}/reviews/{review_id}/comments",
        "read the review comments",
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
        r = _request(
            client,
            "POST",
            f"/repos/{full_name}/pulls/{number}/reviews",
            what="post pull request comments",
            retry=False,
            json={"commit_id": commit_sha, "event": "COMMENT", "body": body, "comments": comments},
        )
        if r.status_code == 422 and comments:
            extra = "\n".join(
                f"- `{c['path']}:{c['line']}` {c['body'].splitlines()[0]}" for c in comments
            )
            r = _request(
                client,
                "POST",
                f"/repos/{full_name}/issues/{number}/comments",
                what="post pull request comments",
                retry=False,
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


def _post(client: httpx.Client, url: str, json: Any) -> httpx.Response:
    """A write: not retried here (M6 Phase 5B decides when a write may be retried); a network
    error still becomes GitHubError."""
    return _request(client, "POST", url, what="write to the repository", retry=False, json=json)


def branch_exists(installation_id: int, full_name: str, branch: str) -> bool:
    token = installation_token(installation_id)
    with _client(token) as client:
        r = _get(
            client, f"/repos/{full_name}/branches/{quote(branch, safe='')}", "check the branch"
        )
    if r.status_code == 404:
        return False
    _check(r, "check the branch")
    return True


def file_at(installation_id: int, full_name: str, path: str, ref: str) -> str:
    """Text of one file at a commit."""
    token = installation_token(installation_id)
    with _client(token) as client:
        r = _get(
            client,
            f"/repos/{full_name}/contents/{quote(path)}",
            "read a file",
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
        commit = _check(
            _get(client, f"/repos/{full_name}/git/commits/{base_sha}", "read the commit"),
            "read the commit",
        )
        tree = _write_check(
            _post(
                client,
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
            _post(
                client,
                f"/repos/{full_name}/git/commits",
                json={"message": message, "tree": tree["sha"], "parents": [base_sha]},
            ),
            "create the commit",
        )
        ref = _post(
            client,
            f"/repos/{full_name}/git/refs",
            json={"ref": f"refs/heads/{branch}", "sha": new_commit["sha"]},
        )
        if ref.status_code == 422:
            raise GitHubError("Branch already exists.", 422)
        _write_check(ref, "create the branch")
        pull = _write_check(
            _post(
                client,
                f"/repos/{full_name}/pulls",
                json={"title": title, "head": branch, "base": base_branch, "body": body},
            ),
            "open the pull request",
        )
    return CreatedPull(int(pull["number"]), pull["html_url"])
