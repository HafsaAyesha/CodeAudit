"""GitHub failures and the reliability requirements REL-3 to REL-6 (M6 Phase 5B).

- REL-3, earlier results and settings unchanged: test_failed_scan_changes_nothing_earlier, and
  for a validation job test_failed_validation_changes_nothing_earlier.
- REL-4, failure saved with stage and reason: test_github_failure_is_recorded_with_stage_and_reason
  (a validation job: test_failed_validation_changes_nothing_earlier)
  (shown within 10 seconds: frontend ``scans.test.tsx``).
- REL-5, restart without re-entering settings:
  test_failed_scan_can_start_again_with_the_same_configuration,
  test_failed_validation_can_be_retried.
- REL-6, GitHub down and the rest works: test_github_outage_breaks_only_github_operations.

GitHub is the fake repository of ``test_diff_scans`` behind ``Flaky``, which answers chosen
requests with failures first. Waits are skipped (``tests/conftest.py``).
"""

import httpx
import pytest
from sqlalchemy import select

from app.persistence.database.models import Finding, GitHubConnection, Scan
from app.persistence.github import client as github
from tests.functional.repository_integration.test_github import gh  # noqa: F401  (fixture)
from tests.outside_scope.integration.test_ai_fixes import add_key, fake, fix_inline  # noqa: F401  (fixtures)
from tests.outside_scope.integration.test_diff_scans import REPO, github_project, repo_gh, start  # noqa: F401
from tests.outside_scope.integration.test_scans import BAD, analysers, inline, scan, upload_project  # noqa: F401
from tests.outside_scope.integration.test_validation import (  # noqa: F401
    GOOD_RUN,
    latest,
    validate,
    validate_inline,
)


class Flaky:
    """Passes requests to the fake GitHub, except that `fail[part]` answers the next requests
    whose path contains `part` (a Response, an exception, or None to pass that one through),
    and `down` makes every request a network error."""

    def __init__(self, inner) -> None:
        self.inner = inner
        self.fail: dict[str, list] = {}
        self.down = False

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if self.down:
            raise httpx.ConnectError("[Errno 101] Network is unreachable")
        for part, answers in self.fail.items():
            if part in request.url.path and answers:
                answer = answers.pop(0)
                if answer is None:
                    break
                if isinstance(answer, Exception):
                    raise answer
                return answer
        return self.inner(request)


@pytest.fixture
def flaky(repo_gh):  # noqa: F811
    fake_github = Flaky(repo_gh)
    github.set_transport(httpx.MockTransport(fake_github))
    return fake_github


def failing(status: int, message: str = "failed", headers: dict | None = None) -> list:
    return [httpx.Response(status, headers=headers or {}, json={"message": message})] * 2


# Where GitHub fails, the failure, and the reason the scan is saved with.
FAILURE_POINTS = {
    "snapshot": (
        "/zipball/",
        failing(503),
        "GitHub error: GitHub could not download the repository (HTTP 503).",
    ),
    "comparison": (
        "/compare/",
        failing(503),
        "GitHub error: GitHub could not compare revisions (HTTP 503).",
    ),
    # Starting the scan checks access (FR3.11); the job's own token request is refused.
    "authorization": (
        "/access_tokens",
        [None, *failing(401, "Bad credentials")],
        "GitHub error: GitHub refused access while trying to access the installation.",
    ),
    "rate limit after the retry": (
        f"/repos/{REPO}/commits/",
        failing(429, headers={"retry-after": "1"}),
        "GitHub error: GitHub rate limit reached. Try again later.",
    ),
}


def configured_project(client, db) -> int:
    """A GitHub project with saved settings and one completed scan whose findings have
    known statuses: one Open, one Ignored."""
    project_id = github_project(client)
    saved = client.put(
        f"/api/projects/{project_id}/settings/exclusions",
        json={"exclusions": ["venv", "docs/**"], "pr_comments_enabled": True},
    )
    assert saved.status_code == 200, saved.text
    rules = client.put(
        f"/api/projects/{project_id}/settings/rules",
        json={"enabled_analysers": ["STATIC", "ML"], "rule_settings": {}},
    )
    assert rules.status_code == 200, rules.text
    first = scan(client, project_id)
    assert first["status"] == "COMPLETED", first
    return project_id


def snapshot_of(client, db, project_id) -> dict:
    db.expire_all()
    return {
        "settings": {
            k: v
            for k, v in client.get(f"/api/projects/{project_id}/settings").json().items()
            if k != "updated_at"
        },
        "scans": [
            client.get(f"/api/projects/{project_id}/scans/{s.scan_number}").json()
            for s in db.scalars(select(Scan).order_by(Scan.id)).all()
        ],
        "findings": sorted(
            (f.id, f.status, f.file_path, f.line_start) for f in db.scalars(select(Finding)).all()
        ),
    }


def new_scan(client, project_id, point) -> dict:
    if point == "comparison":
        response = start(
            client, project_id, diff_mode="REVISIONS", base="main", head="feature/refunds"
        )
    else:
        response = client.post(f"/api/projects/{project_id}/scans", json={"analysers": ["STATIC"]})
    assert response.status_code == 201, response.text
    number = response.json()["scan_number"]
    return client.get(f"/api/projects/{project_id}/scans/{number}").json()


# ------------------------------------------------------------------ REL-3


@pytest.mark.parametrize("point", list(FAILURE_POINTS))
def test_failed_scan_changes_nothing_earlier(user_client, flaky, inline, db, point):  # noqa: F811
    project_id = configured_project(user_client, db)
    [finding] = db.scalars(select(Finding)).all()
    finding.status = "IGNORED"
    db.commit()
    before = snapshot_of(user_client, db, project_id)

    part, answers, reason = FAILURE_POINTS[point]
    flaky.fail[part] = list(answers)
    failed = new_scan(user_client, project_id, point)
    assert failed["status"] == "FAILED", failed
    assert failed["failure_reason"] == reason

    after = snapshot_of(user_client, db, project_id)
    assert after["settings"] == before["settings"]
    assert after["scans"][:-1] == before["scans"]  # earlier scans as they were
    assert after["findings"] == before["findings"]  # statuses kept, nothing new
    assert "FIXED" not in {status for _, status, _, _ in after["findings"]}


# ------------------------------------------------------------------ REL-4


def test_github_failure_is_recorded_with_stage_and_reason(user_client, flaky, inline, db):  # noqa: F811
    project_id = github_project(user_client)
    flaky.fail["/zipball/"] = failing(503)
    response = user_client.post(f"/api/projects/{project_id}/scans", json={"analysers": ["STATIC"]})
    assert response.status_code == 201, response.text
    body = user_client.get(f"/api/projects/{project_id}/scans/1").json()
    assert body["status"] == "FAILED"
    assert body["current_stage"] == "PREPARING_SNAPSHOT"
    assert body["failure_reason"] == FAILURE_POINTS["snapshot"][2]
    assert body["finished_at"] is not None


# ------------------------------------------------------------------ REL-5


def test_failed_scan_can_start_again_with_the_same_configuration(user_client, flaky, inline, db):  # noqa: F811
    project_id = configured_project(user_client, db)
    settings = user_client.get(f"/api/projects/{project_id}/settings").json()
    flaky.fail["/zipball/"] = failing(503)
    body = {"analysers": ["STATIC"]}
    first = user_client.post(f"/api/projects/{project_id}/scans", json=body).json()
    assert (
        user_client.get(f"/api/projects/{project_id}/scans/{first['scan_number']}").json()["status"]
        == "FAILED"
    )

    # GitHub works again: the same request, and nothing re-entered.
    again = user_client.post(f"/api/projects/{project_id}/scans", json=body)
    assert again.status_code == 201, again.text
    done = user_client.get(f"/api/projects/{project_id}/scans/{again.json()['scan_number']}").json()
    assert done["status"] == "COMPLETED", done
    assert user_client.get(f"/api/projects/{project_id}/settings").json() == settings


def test_failed_validation_can_be_retried(
    user_client,
    flaky,
    inline,
    fake,  # noqa: F811
    fix_inline,  # noqa: F811
    validate_inline,  # noqa: F811
    db,
):
    project_id = github_project(user_client)
    assert scan(user_client, project_id)["status"] == "COMPLETED"
    add_key(user_client)
    fake["GEMINI"].replies = [GOOD_RUN]
    [item] = user_client.get(f"/api/projects/{project_id}/findings").json()["items"]
    user_client.post(f"/api/projects/{project_id}/fixes", json={"finding_ids": [item["id"]]})
    [card] = user_client.get(f"/api/projects/{project_id}/fixes").json()["items"]
    assert card["status"] == "READY", card

    flaky.fail["/zipball/"] = failing(503)
    assert validate(user_client, project_id, [card["id"]]).status_code == 202
    failed = latest(user_client, project_id)["validation"]
    assert failed["status"] == "FAILED"
    assert "GitHub could not download the repository" in failed["failure_reason"]

    # Retry: the same fix again, nothing else entered.
    assert validate(user_client, project_id, [card["id"]]).status_code == 202
    retried = latest(user_client, project_id)["validation"]
    assert retried["id"] != failed["id"]
    assert retried["status"] == "COMPLETED", retried
    assert [f["verdict"] for f in retried["fixes"]] == ["PASSED"]


def test_failed_validation_changes_nothing_earlier(
    user_client,
    flaky,
    inline,
    fake,  # noqa: F811
    fix_inline,  # noqa: F811
    validate_inline,  # noqa: F811
    db,
):
    """REL-3 and REL-4 name validation jobs too: a GitHub failure while preparing the scanned
    code is saved with its stage and reason, and changes no settings, scan results, finding
    statuses or fix cards."""
    project_id = configured_project(user_client, db)
    add_key(user_client)
    fake["GEMINI"].replies = [GOOD_RUN]
    [item] = user_client.get(f"/api/projects/{project_id}/findings").json()["items"]
    user_client.post(f"/api/projects/{project_id}/fixes", json={"finding_ids": [item["id"]]})
    [card] = user_client.get(f"/api/projects/{project_id}/fixes").json()["items"]
    assert card["status"] == "READY", card
    before = snapshot_of(user_client, db, project_id)

    flaky.fail["/zipball/"] = failing(503)
    assert validate(user_client, project_id, [card["id"]]).status_code == 202
    failed = latest(user_client, project_id)["validation"]
    assert failed["status"] == "FAILED"
    assert failed["current_stage"] == "PREPARING"
    assert "GitHub could not download the repository (HTTP 503)" in failed["failure_reason"]
    assert failed["finished_at"] is not None

    assert snapshot_of(user_client, db, project_id) == before
    [after] = user_client.get(f"/api/projects/{project_id}/fixes").json()["items"]
    assert (after["status"], after["diff"]) == (card["status"], card["diff"])


# ------------------------------------------------------------------ REL-6


def test_github_outage_breaks_only_github_operations(user_client, flaky, inline, db):  # noqa: F811
    github_id = github_project(user_client)
    flaky.down = True

    # A local repository uploads, and its project scans in full and lists its findings.
    local_id, _ = upload_project(user_client, {"app/a.py": BAD})
    local = scan(user_client, local_id)
    assert local["status"] == "COMPLETED", local
    findings = user_client.get(f"/api/projects/{local_id}/findings")
    assert findings.status_code == 200 and len(findings.json()["items"]) == 1

    # The GitHub tab shows the error and keeps the account.
    repos = user_client.get("/api/github/repositories")
    assert repos.status_code >= 500
    assert "could not be reached" in repos.json()["detail"]["message"]
    db.expire_all()
    assert db.scalar(select(GitHubConnection)).status == "CONNECTED"
    assert user_client.get("/api/github/connection").json()["status"] == "CONNECTED"

    # A GitHub project's scan fails with GitHub's message. Starting it checks access first
    # (FR3.11), so it is refused at once and no scan is queued.
    refused = user_client.post(f"/api/projects/{github_id}/scans", json={"analysers": ["STATIC"]})
    assert refused.status_code == 502
    assert refused.json()["detail"]["message"] == (
        "GitHub could not be reached while trying to access the installation."
    )
    db.expire_all()
    assert db.scalar(select(GitHubConnection)).status == "CONNECTED"
