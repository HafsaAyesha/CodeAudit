"""M6 Phase 1B: GitHub credentials never leak (SEC-3, SEC-4) and cookies are Secure in
production (SEC-2). SRS 2.0, Section 2.7.

Where each credential may exist:

- App private key and client secret: environment secret and process memory only.
- App JWT, installation token, user OAuth token, the download link token: memory for one call.
- ``github_connections``: installation id, account login, account type, status, repository
  count and times only.

Each test runs a real flow through the API against a fake GitHub and checks every response
body, redirect, error, log line (with tracebacks) and every database row for the secret
strings the fake handed out or received. Backups copy the database, so if no table holds a
credential, no backup can either. This covers M6's GitHub paths; the LLM provider path (M4)
is outside this file.
"""

import gzip
import io
import logging
import traceback
import zipfile

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import inspect, select

from app.core.config import get_settings
from app.persistence.database.models import Base
from app.persistence.database.session import get_engine
from app.persistence.github import client as github
from tests.functional.repository_integration.test_github import PEM
from tests.functional.repository_integration.test_github import gh as gh  # noqa: F401  (fixture)
from tests.outside_scope.integration.test_diff_scans import (
    REPO,
    RepoGitHub,
    github_project,
    start,
    zipball,
)
from tests.outside_scope.integration.test_scans import analysers, inline  # noqa: F401  (fixtures)

CLIENT_SECRET = "cs-7d41e9b2-client-secret"
DOWNLOAD_TOKEN = "AAB7DLTOKEN93XQ4KZ"  # GitHub's zipball redirect carries a token in the URL
PEM_KEY_LINE = PEM.splitlines()[1]
FIXED_SECRETS = (
    "user-token",
    "inst-token",
    CLIENT_SECRET,
    PEM_KEY_LINE,
    "PRIVATE KEY",
    DOWNLOAD_TOKEN,
)
GITHUB_CONNECTION_COLUMNS = {
    "id",
    "user_id",
    "installation_id",
    "account_login",
    "account_type",
    "status",
    "repository_count",
    "connected_at",
    "last_refreshed_at",
}


class RecordingGitHub(RepoGitHub):
    """The diff-scan fake, recording every Authorization header it receives (so the tests
    know the real App JWTs) and answering a zipball like GitHub does: a redirect to
    codeload with a short-lived token in the query string."""

    def __init__(self):
        super().__init__()
        self.authorizations: set[str] = set()
        self.codeload_auth: list[str] = []
        self.fail: str | None = None  # "500" or "transport"

    def __call__(self, request: httpx.Request) -> httpx.Response:
        auth = request.headers.get("authorization", "")
        if auth:
            self.authorizations.add(auth.removeprefix("Bearer "))
        if self.fail == "transport":
            raise httpx.ConnectError("[Errno 104] Connection reset by peer", request=request)
        if self.fail == "500" and request.url.path == "/installation/repositories":
            return httpx.Response(500, json={"message": f"Server Error for {auth}"})
        if request.url.host == "codeload.github.com":
            self.codeload_auth.append(auth)
            sha = request.url.path.rsplit("/", 1)[1]
            return httpx.Response(200, content=zipball(sha))
        zip_prefix = f"/repos/{REPO}/zipball/"
        if request.url.path.startswith(zip_prefix):
            sha = request.url.path.removeprefix(zip_prefix)
            location = f"https://codeload.github.com/{REPO}/legacy.zip/{sha}?token={DOWNLOAD_TOKEN}"
            return httpx.Response(302, headers={"location": location})
        return super().__call__(request)

    def secrets(self) -> tuple[str, ...]:
        return FIXED_SECRETS + tuple(a for a in self.authorizations if a)


@pytest.fixture
def fake(gh, monkeypatch):  # noqa: F811
    monkeypatch.setattr(get_settings(), "github_app_client_secret", CLIENT_SECRET)
    monkeypatch.setattr(get_settings(), "storage_backend", "database")
    recording = RecordingGitHub()
    github.set_transport(httpx.MockTransport(recording))
    return recording


def assert_no_secret(text: str, secrets: tuple[str, ...], where: str) -> None:
    for secret in secrets:
        assert secret not in text, f"{secret[:16]}… found in {where}"


def page(response: httpx.Response) -> str:
    return f"{response.status_code} {response.headers.get('location', '')} {response.text}"


def run_m6_flow(client: TestClient) -> list[str]:
    """Every M6 GitHub step a user takes, returning each response's status, redirect and body."""
    pages = []
    url = client.post("/api/github/connect").json()["url"]
    state = url.split("state=")[1].split("&")[0]
    callback = client.get(
        "/api/github/callback",
        params={"state": state, "code": "abc", "installation_id": 42, "setup_action": "install"},
        follow_redirects=False,
    )
    assert callback.headers["location"].endswith("?connected=1")
    pages.append(page(callback))
    pages.append(page(client.get("/api/github/connection")))
    pages.append(page(client.get("/api/github/repositories")))
    pages.append(page(client.get("/api/github/repositories")))  # refresh (FR3.14)
    pages.append(page(client.get(f"/api/github/repositories/{REPO}/branches")))
    project_id = github_project(client, comments=True)  # connects again: same installation
    pages.append(page(client.get(f"/api/projects/{project_id}")))
    pages.append(page(client.get(f"/api/projects/{project_id}/folders")))
    pages.append(page(client.get(f"/api/projects/{project_id}/pull-requests")))
    full = client.post(f"/api/projects/{project_id}/scans", json={"analysers": ["STATIC"]})
    assert full.status_code == 201, full.text
    pages.append(page(full))
    diff = start(client, project_id, diff_mode="PULL_REQUEST", pr_number=42)
    assert diff.status_code == 201, diff.text
    pages.append(page(diff))
    for number in (1, 2):
        scan = client.get(f"/api/projects/{project_id}/scans/{number}")
        assert scan.json()["status"] == "COMPLETED", scan.text
        pages.append(page(scan))
    pages.append(page(client.get(f"/api/projects/{project_id}/scans")))
    return pages


def table_text(db_session) -> str:
    """Every row of every table as text; stored blobs are unpacked (gzip, ZIP members)."""
    parts = []
    with get_engine().connect() as conn:
        for table in Base.metadata.sorted_tables:
            for row in conn.execute(select(table)):
                for value in row:
                    if isinstance(value, (bytes, memoryview)):
                        parts.append(_blob_text(bytes(value)))
                    else:
                        parts.append(str(value))
    return "\n".join(parts)


def _blob_text(data: bytes) -> str:
    if data[:2] == b"\x1f\x8b":
        data = gzip.decompress(data)
    if data[:2] == b"PK":
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            data = b"\n".join(zf.read(n) for n in zf.namelist())
    return data.decode("latin-1")


# ----------------------------------------------------------------------- the whole flow


def test_no_credential_in_any_response_or_log_across_the_m6_flow(user_client, fake, inline, caplog):
    caplog.set_level(logging.DEBUG)
    pages = run_m6_flow(user_client)
    pages.append(page(user_client.delete("/api/github/connection")))

    secrets = fake.secrets()
    assert len(fake.authorizations) > 2  # App JWTs were really sent, so they are checked
    assert fake.reviews, "the PR review was posted, so that path is covered too"
    for i, text in enumerate(pages):
        assert_no_secret(text, secrets, f"response {i}")
    assert_no_secret(caplog.text, secrets, "logs")
    # The installation token isn't sent on to codeload with the download redirect.
    assert fake.codeload_auth and all(a == "" for a in fake.codeload_auth)


def test_no_table_holds_a_credential(user_client, fake, inline, db):
    run_m6_flow(user_client)
    assert_no_secret(table_text(db), fake.secrets(), "the database")
    user_client.delete("/api/github/connection")
    assert_no_secret(table_text(db), fake.secrets(), "the database after revoking")


def test_github_connections_columns_are_pinned():
    """A future token or secret column fails here first."""
    columns = {c["name"] for c in inspect(get_engine()).get_columns("github_connections")}
    assert columns == GITHUB_CONNECTION_COLUMNS


# ---------------------------------------------------------------------- failure paths


def _fail_and_collect(client: TestClient, fake: RecordingGitHub, mode: str) -> list[str]:
    if mode == "401":
        fake.installation_status = 401
    else:
        fake.fail = mode
    return [
        page(client.get("/api/github/repositories")),
        page(client.get(f"/api/github/repositories/{REPO}/branches")),
        page(client.get("/api/github/connection")),
    ]


@pytest.mark.parametrize("mode", ["401", "500", "transport"])
def test_no_credential_in_errors_or_tracebacks(user_client, fake, caplog, db, mode):
    caplog.set_level(logging.DEBUG)
    github_project(user_client)
    # Unexpected errors become a plain 500 for the browser, as in production.
    client = TestClient(user_client.app, raise_server_exceptions=False)
    client.cookies = user_client.cookies
    pages = _fail_and_collect(client, fake, mode)
    assert any(p.startswith(("409", "502", "500")) for p in pages), pages

    secrets = fake.secrets()
    for i, text in enumerate(pages):
        assert_no_secret(text, secrets, f"{mode} response {i}")
    tracebacks = "\n".join(
        logging.Formatter().formatException(r.exc_info) for r in caplog.records if r.exc_info
    )
    assert_no_secret(caplog.text + tracebacks, secrets, f"{mode} logs")
    assert_no_secret(table_text(db), secrets, f"{mode} database")


def test_transport_failure_traceback_holds_no_credential(user_client, fake):
    """A transport error can reach the server log as a traceback (uvicorn prints it in
    production; the test client doesn't log it), so the traceback is checked directly.
    Since M6 Phase 5A it is a GitHubError without the httpx error chained to it."""
    github_project(user_client)
    fake.fail = "transport"
    with pytest.raises(github.GitHubError) as raised:
        github.list_repositories(42)
    assert str(raised.value) == (
        "GitHub could not be reached while trying to access the installation."
    )
    text = "".join(traceback.format_exception(raised.value))
    assert "httpx" not in text and "Connection reset" not in text
    assert_no_secret(text, fake.secrets(), "the traceback")


def test_github_error_messages_hold_no_header_or_token():
    for status in (401, 403, 404, 429, 500):
        response = httpx.Response(
            status,
            json={"message": "Bad credentials for Bearer inst-token"},
            request=httpx.Request(
                "GET", "https://api.github.com/x", headers={"Authorization": "Bearer inst-token"}
            ),
        )
        with pytest.raises(github.GitHubError) as raised:
            github._check(response, "list repositories")
        assert "inst-token" not in str(raised.value)
        assert "Bearer" not in str(raised.value)


@pytest.mark.parametrize("status", [401, 403, 404, 422, 500, 502])
def test_write_error_messages_hold_no_header_or_token(status):
    """Since M6 Phase 5B a failed write shows GitHub's own message (422 and 5xx). Even if
    that text held the request's token, a Bearer value or a GitHub-shaped token, none of it
    reaches the error (SEC-4)."""
    leaked = "ghs_" + "a" * 36
    response = httpx.Response(
        status,
        json={"message": f"Bad credentials inst-token, Bearer other-token, {leaked}"},
        request=httpx.Request(
            "POST", "https://api.github.com/x", headers={"Authorization": "Bearer inst-token"}
        ),
    )
    with pytest.raises(github.GitHubError) as raised:
        github._write_check(response, "create a branch")
    text = str(raised.value)
    for secret in ("inst-token", "other-token", leaked):
        assert secret not in text
    if status in (422, 500, 502):
        assert "Bad credentials [redacted]" in text  # GitHub's text is still shown


def test_github_message_keeps_ordinary_text():
    response = httpx.Response(
        422,
        json={"message": "Reference already exists"},
        request=httpx.Request("POST", "https://api.github.com/x"),
    )
    assert github._github_message(response) == "Reference already exists"


# ------------------------------------------------------------------- SEC-2: cookies


def test_cookies_are_secure_in_production(user_client, fake, monkeypatch):
    monkeypatch.setattr(get_settings(), "environment", "production")
    state_cookie = user_client.post("/api/github/connect").headers["set-cookie"]
    assert "Secure" in state_cookie and "HttpOnly" in state_cookie
    session_cookie = user_client.post(
        "/api/auth/login", json={"email": "sara@example.com", "password": "Secret123"}
    ).headers["set-cookie"]
    assert "Secure" in session_cookie and "HttpOnly" in session_cookie
