"""Safe GitHub write retries seen through the API (M6 Phase 5B; FR9.15, FR9.16, FR17.9).

The real GitHub client runs against a fake repository (``FakeRepo``), so what reaches the
user, the database and GitHub is checked together. The client-level cases are in
``tests/unit/repository_integration/test_github_retry.py``.

These live in their own file because ``test_ai_fixes`` is imported by ``test_validation``,
whose delivery helpers they use.
"""

import json

import httpx
import pytest
from sqlalchemy import select

from app.persistence.database.models import Delivery, FixSuggestion, PrComment, Scan
from app.persistence.github import client as github
from tests.functional.repository_integration.test_github import gh  # noqa: F401  (fixture)
from tests.outside_scope.integration.test_ai_fixes import fake, fix_inline  # noqa: F401  (fixtures)
from tests.outside_scope.integration.test_diff_scans import github_project, repo_gh, start  # noqa: F401
from tests.outside_scope.integration.test_scans import analysers, inline  # noqa: F401  (fixtures)
from tests.outside_scope.integration.test_validation import (  # noqa: F401  (fixtures)
    GOOD_OTHER,
    GOOD_RUN,
    TWO,
    as_github,
    granted,
    latest,
    setup,
    validate,
    validate_inline,
)
from tests.unit.repository_integration.test_github_retry import FakeRepo, resp

BRANCH = "codeaudit/fix-scan-1-unsafe-code-execution"


@pytest.fixture
def approved(user_client, fake, inline, fix_inline, validate_inline, as_github, monkeypatch):  # noqa: F811
    """A GitHub project with one validated, approved fix, and its fake repository."""
    project_id, _, cards = setup(user_client, fake, replies=[GOOD_RUN, GOOD_OTHER])
    validate(user_client, project_id, [cards[0]["id"]])
    v = latest(user_client, project_id)["validation"]
    user_client.post(
        f"/api/projects/{project_id}/validations/{v['id']}/approve",
        json={"fix_ids": [cards[0]["id"]]},
    )
    as_github(project_id)
    repo = FakeRepo("acme/payments", base="v1", files={"app/a.py": TWO.decode()})
    monkeypatch.setattr(github, "installation_token", lambda installation_id: "t")
    monkeypatch.setattr(github, "ensure_repository", granted)
    github.set_transport(httpx.MockTransport(repo))
    yield project_id, cards[0]["id"], repo
    github.set_transport(None)


def deliver(client, project_id):
    return client.post(
        f"/api/projects/{project_id}/deliveries",
        json={"type": "PULL_REQUEST", "branch_name": BRANCH, "pr_title": "Fix"},
    )


def still_approved(db, fix_id) -> bool:
    db.expire_all()
    s = db.get(FixSuggestion, fix_id)
    return bool(s.approved) and s.delivery_id is None


def test_pre_existing_branch_is_refused_before_any_write(user_client, approved, db):
    """FR9.15: an existing branch is refused before anything is written."""
    project_id, fix_id, repo = approved
    repo.refs[BRANCH] = "d" * 40
    response = deliver(user_client, project_id)
    assert response.status_code == 409
    assert response.json()["detail"]["message"] == "Branch already exists."
    assert [k for m, k in repo.requests if m == "POST"] == []  # no tree, commit, ref or PR
    assert repo.refs == {BRANCH: "d" * 40}
    assert still_approved(db, fix_id) and db.scalar(select(Delivery)) is None


def test_reconciled_pr_gives_exactly_one_delivery(user_client, approved, db):
    project_id, fix_id, repo = approved
    repo.fail = {"pull": ["lost"]}  # GitHub opened the PR; its answer was lost
    response = deliver(user_client, project_id)
    assert response.status_code == 201, response.text
    assert response.json()["pr_number"] == 5
    assert repo.posts("pull") == 1 and len(repo.pulls) == 1
    [delivery] = db.scalars(select(Delivery)).all()
    assert delivery.pr_url == "https://github.com/acme/payments/pull/5"
    db.expire_all()
    assert db.get(FixSuggestion, fix_id).delivery_id == delivery.id


def test_delivery_failure_leaves_fixes_approved(user_client, approved, db):
    """E9.16: two 503s on the PR, nothing created: GitHub's message, fixes stay Approved."""
    project_id, fix_id, repo = approved
    repo.fail = {"pull": [resp(503, message="Service unavailable")] * 2}
    response = deliver(user_client, project_id)
    assert response.status_code == 502
    assert response.json()["detail"]["message"] == (
        "GitHub could not open the pull request (HTTP 503): Service unavailable. "
        f"The branch {BRANCH} was created on GitHub. Delete it there or choose another branch "
        "name before trying again."  # the branch was made before the PR failed (Phase 7B)
    )
    assert repo.posts("pull") == 2 and repo.pulls == []
    assert still_approved(db, fix_id) and db.scalar(select(Delivery)) is None


def test_unconfirmed_pr_is_reported_and_leaves_fixes_approved(user_client, approved, db):
    project_id, fix_id, repo = approved
    repo.fail = {"pull": ["timeout"]}
    repo.unreadable = {"pull_list"}
    response = deliver(user_client, project_id)
    assert response.status_code == 502
    assert "couldn't confirm it. Check the repository" in response.json()["detail"]["message"]
    assert repo.posts("pull") == 1
    assert still_approved(db, fix_id) and db.scalar(select(Delivery)) is None


# ------------------------------------------------------------------ a leftover branch (M6 Phase 7B)


def test_branch_created_but_pr_failed_reports_branch_name(user_client, approved, db):
    """The ref POST worked, then GitHub refused the PR. CodeAudit never deletes a branch, so
    it names the branch it left behind."""
    project_id, fix_id, repo = approved
    repo.fail = {"pull": [resp(422, message="Validation Failed")]}
    response = deliver(user_client, project_id)
    assert response.status_code == 502
    assert response.json()["detail"]["message"] == (
        "GitHub could not open the pull request: Validation Failed. "
        f"The branch {BRANCH} was created on GitHub. Delete it there or choose another branch "
        "name before trying again."
    )
    assert repo.refs == {BRANCH: "c" * 40}  # left in place, not deleted
    assert ("DELETE", "ref") not in repo.requests
    assert still_approved(db, fix_id) and db.scalar(select(Delivery)) is None


def test_unverified_branch_is_not_reported_as_ours(user_client, approved, db):
    """The ref POST timed out and GitHub couldn't be read to check: the branch may or may not
    exist, so CodeAudit doesn't claim it."""
    project_id, fix_id, repo = approved
    repo.fail = {"ref": ["timeout"]}
    repo.unreadable = {"ref_get"}
    response = deliver(user_client, project_id)
    assert response.status_code == 502
    message = response.json()["detail"]["message"]
    assert "couldn't confirm it" in message
    assert "was created on GitHub" not in message
    assert still_approved(db, fix_id) and db.scalar(select(Delivery)) is None


# ------------------------------------------------------------------ PR comments (M13, FR17.9)


def test_review_carries_this_scans_marker(user_client, repo_gh, inline, db):  # noqa: F811
    project_id = github_project(user_client, comments=True)
    start(user_client, project_id, diff_mode="PULL_REQUEST", pr_number=42)
    scan = db.scalar(select(Scan))
    assert repo_gh.reviews[0]["body"].endswith(f"<!-- codeaudit-scan:{scan.id} -->")


def test_review_timeout_where_our_review_exists_records_it_once(user_client, repo_gh, inline, db):  # noqa: F811
    project_id = github_project(user_client, comments=True)

    def lost(request: httpx.Request) -> None:
        # GitHub saved the review, then the answer was lost.
        body = json.loads(request.content)
        repo_gh.existing_reviews.append(
            {
                "id": 1,
                "user": {"login": "codeaudit-app[bot]"},
                "commit_id": body["commit_id"],
                "body": body["body"],
            }
        )
        raise httpx.ReadTimeout("timed out")

    repo_gh.on_review = lost
    start(user_client, project_id, diff_mode="PULL_REQUEST", pr_number=42)
    body = user_client.get(f"/api/projects/{project_id}/scans/1").json()
    assert body["status"] == "COMPLETED", body
    assert body["summary"]["pr_comments_posted"] == 1
    assert len(repo_gh.reviews) == 1  # one POST, no second review
    assert db.scalar(select(PrComment)).github_comment_id == 100


def test_review_list_unreadable_means_no_retry(user_client, repo_gh, inline, db):  # noqa: F811
    """The POST times out and the list can't be read: no second POST; FR17.9 warning."""
    project_id = github_project(user_client, comments=True)
    repo_gh.review_status = 503
    repo_gh.reviews_unreadable = True
    start(user_client, project_id, diff_mode="PULL_REQUEST", pr_number=42)
    body = user_client.get(f"/api/projects/{project_id}/scans/1").json()
    assert body["status"] == "COMPLETED_WITH_WARNINGS"
    assert body["warnings"][-1]["message"] == "1 PR comment could not be posted to #42."
    assert len(repo_gh.reviews) == 1
    assert db.scalar(select(PrComment)) is None
