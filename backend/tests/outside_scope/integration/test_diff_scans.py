"""Diff-aware scans of a Pull Request or two revisions, and PR comments (FR6.11 to FR6.13)."""

import io
import json
import zipfile

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.business.services.analysis import pr_comments
from app.business.services.scans import scans as scan_service
from app.business.transactions import new_unit_of_work
from app.business.workflows import scan as scan_workflow
from app.business.workflows.scan import run_scan
from app.persistence.database.models import Finding, GitHubConnection, PrComment, Scan
from app.persistence.database.models.scan import ScanAnalyserCoverage
from app.persistence.github import client as github
from tests.functional.repository_integration.test_github import connect
from tests.functional.repository_integration.test_github import gh as gh  # noqa: F401  (fixture)
from tests.outside_scope.integration.test_projects import TreeGitHub
from tests.outside_scope.integration.test_scans import BAD, GOOD, analysers, inline, scan  # noqa: F401

REPO = "acme-labs/payments-service"
SHAS = {"main": "a" * 40, "feature/refunds": "b" * 40}
FILES = {
    "a" * 40: {"app/a.py": GOOD, "app/b.py": BAD, "app/c.py": GOOD},
    "b" * 40: {"app/a.py": BAD, "app/b.py": BAD, "app/c.py": GOOD + b"x = 1\n"},
}
PATCH = "@@ -1,2 +1,2 @@\n def run(x):\n-    return int(x)\n+    return eval(x)\n"


def zipball(sha: str) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, data in FILES[sha].items():
            zf.writestr(f"acme-labs-payments-service-{sha[:7]}/{name}", data)
    return buf.getvalue()


PR = {
    "number": 42,
    "title": "Add refund endpoint",
    "state": "open",
    "user": {"login": "sara"},
    "head": {"ref": "feature/refunds", "sha": "b" * 40},
    "base": {"ref": "main", "sha": "a" * 40},
    "updated_at": "2026-11-28T10:00:00Z",
}
# Two more PRs that must never be listed or scanned: one into another base, one closed.
OTHER_BASE_PR = {
    **PR,
    "number": 43,
    "title": "Merge into develop",
    "base": {"ref": "develop", "sha": "a" * 40},
}
CLOSED_PR = {**PR, "number": 44, "title": "Old refund attempt", "state": "closed"}
PULLS = [PR, OTHER_BASE_PR, CLOSED_PR]


class RepoGitHub(TreeGitHub):
    def __init__(self):
        super().__init__()
        self.reviews: list[dict] = []
        self.issue_comments: list[dict] = []
        self.existing_reviews: list[dict] = []
        self.shas = dict(SHAS)  # branch heads; a test can move a branch
        self.paths: list[str] = []  # every path asked for, in order
        self.compare_files: list[dict] | None = None  # None: the default change set
        self.reviews_unreadable = False
        self.on_review = None  # called on each review POST; may raise to lose the answer
        self.review_status = 200

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        self.paths.append(path)
        prefix = f"/repos/{REPO}"
        if path.startswith(prefix + "/commits/"):
            ref = path.removeprefix(prefix + "/commits/")
            sha = self.shas.get(ref) or (ref if ref in FILES else None)
            return httpx.Response(200, json={"sha": sha}) if sha else httpx.Response(404)
        if path.startswith(prefix + "/zipball/"):
            return httpx.Response(200, content=zipball(path.rsplit("/", 1)[1]))
        if path == prefix + "/pulls" and request.method == "GET":
            # GitHub filters by state (default "open") and base.
            params = request.url.params
            state, base = params.get("state", "open"), params.get("base")
            return httpx.Response(
                200,
                json=[
                    p
                    for p in PULLS
                    if (state == "all" or p["state"] == state)
                    and (base is None or p["base"]["ref"] == base)
                ],
            )
        number = path.removeprefix(prefix + "/pulls/")
        if number.isdigit():
            pull = next((p for p in PULLS if p["number"] == int(number)), None)
            return httpx.Response(200, json=pull) if pull else httpx.Response(404)
        if path.startswith(prefix + "/pulls/"):
            if path.endswith("/reviews") and request.method == "GET":
                # The reviews GitHub holds, as a test planted them (M6 Phase 5B).
                if self.reviews_unreadable:
                    return httpx.Response(500, json={"message": "failed"})
                return httpx.Response(200, json=self.existing_reviews)
            if path.endswith("/reviews"):
                self.calls.append("review")
                self.reviews.append(json.loads(request.content))
                if self.on_review is not None:
                    self.on_review(request)
                return httpx.Response(self.review_status, json={"id": 1})
            if path.endswith("/reviews/1/comments"):
                # GitHub's created inline comments, ids 100, 101, ... in the order sent
                sent = self.reviews[-1]["comments"]
                return httpx.Response(200, json=[{"id": 100 + i, **c} for i, c in enumerate(sent)])
            return httpx.Response(404)
        if path == prefix + "/issues/42/comments" and request.method == "GET":
            return httpx.Response(200, json=[])
        if path == prefix + "/issues/42/comments":
            self.issue_comments.append(json.loads(request.content))
            return httpx.Response(201, json={"id": 2})
        if path.startswith(prefix + "/compare/"):
            assert path.endswith("a" * 40 + "..." + "b" * 40)
            files = self.compare_files
            if files is None:
                files = [
                    {"filename": "app/a.py", "status": "modified", "patch": PATCH},
                    {
                        "filename": "app/c.py",
                        "status": "modified",
                        "patch": "@@ -2,0 +3 @@\n+x = 1",
                    },
                    {"filename": "README.md", "status": "modified", "patch": ""},
                    {"filename": "app/old.py", "status": "removed"},
                ]
            return httpx.Response(200, json={"files": files})
        return super().__call__(request)


@pytest.fixture
def repo_gh(gh):  # noqa: F811
    fake = RepoGitHub()
    github.set_transport(httpx.MockTransport(fake))
    return fake


def github_project(client, comments=False) -> int:
    connect(client)
    response = client.post(
        "/api/projects",
        json={
            "name": "payments-service",
            "source_type": "GITHUB",
            "github_repo_full_name": REPO,
            "branch": "main",
        },
    )
    assert response.status_code == 201, response.text
    project_id = response.json()["id"]
    if comments:
        r = client.put(
            f"/api/projects/{project_id}/settings/exclusions",
            json={"exclusions": [], "pr_comments_enabled": True},
        )
        assert r.status_code == 200, r.text
    return project_id


def start(client, project_id, **body):
    return client.post(
        f"/api/projects/{project_id}/scans",
        json={"scan_type": "DIFF_AWARE", "analysers": ["STATIC"], **body},
    )


def test_added_lines():
    assert github.added_lines(PATCH) == {2}
    patch = "@@ -10,3 +10,4 @@ def f():\n a\n+b\n c\n+d\n\\ No newline at end of file"
    assert github.added_lines(patch) == {11, 13}
    assert github.added_lines(None) == set()


def test_options_and_pull_requests(user_client, repo_gh, analysers):
    project_id = github_project(user_client)
    options = user_client.get(f"/api/projects/{project_id}/scan-options").json()
    assert options["diff_aware_supported"] is True
    assert options["pr_comments_enabled"] is False
    pulls = user_client.get(f"/api/projects/{project_id}/pull-requests").json()
    assert pulls == [
        {
            "number": 42,
            "title": "Add refund endpoint",
            "author": "sara",
            "head_ref": "feature/refunds",
            "base_ref": "main",
            "updated_at": "2026-11-28T10:00:00Z",
        }
    ]


def test_full_github_scan_uses_branch_head(user_client, repo_gh, inline):
    project_id = github_project(user_client)
    result = scan(user_client, project_id)
    assert result["status"] == "COMPLETED", result
    assert result["head_revision"] == "a" * 40
    assert result["source_context"] == "branch:main"
    assert result["summary"]["reported"] == 1  # app/b.py


def test_pull_request_scan_analyses_only_changed_files(user_client, repo_gh, inline, db):
    project_id = github_project(user_client)
    response = start(user_client, project_id, diff_mode="PULL_REQUEST", pr_number=42)
    assert response.status_code == 201, response.text
    body = user_client.get(f"/api/projects/{project_id}/scans/1").json()
    assert body["status"] == "COMPLETED", body
    assert body["scan_type"] == "DIFF_AWARE" and body["pr_number"] == 42
    assert body["base_revision"] == "a" * 40 and body["head_revision"] == "b" * 40
    assert body["source_context"] == "pr:42"
    assert body["changed_file_count"] == 2  # app/a.py and app/c.py, not README or removed
    assert body["diff"]["head_ref"] == "feature/refunds"
    files = {f.file_path for f in db.scalars(select(Finding)).all()}
    assert files == {"app/a.py"}  # app/b.py is bad too but unchanged
    assert repo_gh.reviews == []  # PR comments are off


def test_pull_request_comments(user_client, repo_gh, inline, db):
    project_id = github_project(user_client, comments=True)
    start(user_client, project_id, diff_mode="PULL_REQUEST", pr_number=42)
    body = user_client.get(f"/api/projects/{project_id}/scans/1").json()
    assert body["summary"]["pr_comments_posted"] == 1
    review = repo_gh.reviews[0]
    assert review["commit_id"] == "b" * 40 and review["event"] == "COMMENT"
    assert review["comments"][0]["path"] == "app/a.py" and review["comments"][0]["line"] == 2
    assert "CA-SEC-001" in review["comments"][0]["body"]
    posted = db.scalar(select(PrComment))
    assert posted.pr_number == 42
    # An inline comment keeps its own GitHub comment id and no review id (SDS 3.5.17).
    assert (posted.github_comment_id, posted.github_review_id) == (100, None)
    # Scanning the PR again does not repeat the comment.
    start(user_client, project_id, diff_mode="PULL_REQUEST", pr_number=42)
    again = user_client.get(f"/api/projects/{project_id}/scans/2").json()
    assert again["summary"]["pr_comments_posted"] == 0
    assert len(repo_gh.reviews) == 1


def test_pr_scan_file_now_broken_is_not_stale(user_client, repo_gh, inline, db, monkeypatch):
    """Guards Phase 9: an incremental update must drop the old module and its edges and
    record the new failure."""
    monkeypatch.setitem(FILES["a" * 40], "app/a.py", BAD)  # base: a finding in app/a.py
    monkeypatch.setitem(FILES["b" * 40], "app/a.py", b"def run(x:\n    return eval(x)\n")
    indexes = []
    real_build = scan_workflow.build_index

    def keep_index(root, files, **kwargs):
        indexes.append((kwargs.get("saved"), real_build(root, files, **kwargs)))
        return indexes[-1][1]

    monkeypatch.setattr(scan_workflow, "build_index", keep_index)
    project_id = github_project(user_client)
    full = scan(user_client, project_id)
    assert full["status"] == "COMPLETED", full
    earlier = {
        f.id: f.status for f in db.scalars(select(Finding)).all() if f.file_path == "app/a.py"
    }
    assert list(earlier.values()) == ["OPEN"]

    start(user_client, project_id, diff_mode="PULL_REQUEST", pr_number=42)
    body = user_client.get(f"/api/projects/{project_id}/scans/2").json()
    assert body["status"] == "COMPLETED_WITH_WARNINGS", body
    assert [(w["type"], w["file"], w["category"]) for w in body["warnings"]] == [
        ("PARSE_FAILED", "app/a.py", "syntax")
    ]
    rows = db.scalars(
        select(ScanAnalyserCoverage).where(ScanAnalyserCoverage.file_path == "app/a.py")
    ).all()
    assert [r.coverage_status for r in rows if r.scan_id == body["id"]] == ["PARSE_FAILED"]
    saved, index = indexes[-1]
    assert saved is not None and "app/a.py" in saved  # the old entry was offered for reuse
    assert "app/a.py" not in index.by_path and "app.a" not in index.modules
    assert "app.a" not in index.graph and [f.path for f in index.parse_failures] == ["app/a.py"]
    db.expire_all()
    for finding_id, status in earlier.items():
        assert db.get(Finding, finding_id).status == status  # not Fixed


def test_targets_separate_from_context(user_client, repo_gh, inline, monkeypatch):
    # app/b.py is unchanged and imports app/a.py; the PR changes app/a.py and app/c.py.
    for sha in FILES:
        monkeypatch.setitem(FILES[sha], "app/b.py", b"import app.a\nimport app.c\n" + BAD)
    contexts = []
    real_context = scan_workflow.AnalysisContext

    def record(**kwargs):
        contexts.append(real_context(**kwargs))
        return contexts[-1]

    monkeypatch.setattr(scan_workflow, "AnalysisContext", record)
    project_id = github_project(user_client)
    start(user_client, project_id, diff_mode="PULL_REQUEST", pr_number=42)
    body = user_client.get(f"/api/projects/{project_id}/scans/1").json()
    assert body["status"] == "COMPLETED", body
    [ctx] = contexts
    assert ctx.target_files == ("app/a.py", "app/c.py")  # only the changed files
    assert set(ctx.index.by_path) == {"app/a.py", "app/b.py", "app/c.py"}  # whole repository
    assert {("app.b", "app.a"), ("app.b", "app.c")} <= set(ctx.index.graph.edges)


def test_ignored_findings_are_not_posted(user_client, repo_gh, inline, db):
    project_id = github_project(user_client)
    start(user_client, project_id, diff_mode="PULL_REQUEST", pr_number=42)
    for f in db.scalars(select(Finding)).all():
        f.status = "IGNORED"
    db.commit()
    user_client.put(
        f"/api/projects/{project_id}/settings/exclusions",
        json={"exclusions": [], "pr_comments_enabled": True},
    )
    start(user_client, project_id, diff_mode="PULL_REQUEST", pr_number=42)
    body = user_client.get(f"/api/projects/{project_id}/scans/2").json()
    assert body["status"] == "COMPLETED"
    assert body["diff"]["pr_comments"] is True
    assert repo_gh.reviews == []


def test_comment_failure_is_a_warning(user_client, repo_gh, inline, db):
    project_id = github_project(user_client, comments=True)
    repo_gh.review_status = 500
    start(user_client, project_id, diff_mode="PULL_REQUEST", pr_number=42)
    body = user_client.get(f"/api/projects/{project_id}/scans/1").json()
    assert body["status"] == "COMPLETED_WITH_WARNINGS"
    assert body["warnings"][-1]["message"] == "1 PR comment could not be posted to #42."
    assert len(db.scalars(select(Finding)).all()) == 1  # findings are kept
    assert db.scalar(select(PrComment)) is None


def test_inline_positions_rejected_falls_back_to_a_comment(user_client, repo_gh, inline, db):
    project_id = github_project(user_client, comments=True)
    repo_gh.review_status = 422
    start(user_client, project_id, diff_mode="PULL_REQUEST", pr_number=42)
    body = user_client.get(f"/api/projects/{project_id}/scans/1").json()
    assert body["status"] == "COMPLETED"
    assert "app/a.py:2" in repo_gh.issue_comments[0]["body"]
    posted = db.scalar(select(PrComment))
    assert (posted.github_comment_id, posted.github_review_id) == (2, None)


THREE = (
    b"def run(x):\n    return eval(x)\n\n\n"
    b"def two(y):\n    return eval(y)\n\n\n"
    b"def three(z):\n    return eval(z)\n"
)
# A patch that adds all ten lines of THREE: lines 2, 6 and 10 hold findings.
ALL_ADDED = "@@ -0,0 +1,10 @@\n" + "".join("+\n" for _ in range(10))


def comment_rows(db) -> set[tuple]:
    return {
        (f.file_path, f.line_start, c.github_comment_id, c.github_review_id)
        for c, f in db.execute(
            select(PrComment, Finding).join(Finding, Finding.id == PrComment.finding_id)
        ).all()
    }


def test_findings_on_unchanged_lines_are_not_posted(user_client, repo_gh, inline, db, monkeypatch):
    """FR17.8: the PR adds line 2 only. Lines 6 and 10 hold findings on unchanged lines of a
    changed file: neither posted inline, nor listed, nor saved."""
    monkeypatch.setitem(FILES["b" * 40], "app/a.py", THREE)
    project_id = github_project(user_client, comments=True)
    start(user_client, project_id, diff_mode="PULL_REQUEST", pr_number=42)
    body = user_client.get(f"/api/projects/{project_id}/scans/1").json()
    assert body["status"] == "COMPLETED", body
    assert body["summary"]["pr_comments_posted"] == 1
    review = repo_gh.reviews[0]
    assert [c["line"] for c in review["comments"]] == [2]
    assert "app/a.py:6" not in review["body"] and "app/a.py:10" not in review["body"]
    assert comment_rows(db) == {("app/a.py", 2, 100, None)}


def test_overflow_findings_share_the_review_id(user_client, repo_gh, inline, db, monkeypatch):
    """Eligible findings beyond the inline limit are listed in the review body and store the
    review's id (SDS 3.5.17)."""
    monkeypatch.setattr(pr_comments, "MAX_INLINE", 1)
    monkeypatch.setitem(FILES["b" * 40], "app/a.py", THREE)
    repo_gh.compare_files = [{"filename": "app/a.py", "status": "modified", "patch": ALL_ADDED}]
    project_id = github_project(user_client, comments=True)
    start(user_client, project_id, diff_mode="PULL_REQUEST", pr_number=42)
    body = user_client.get(f"/api/projects/{project_id}/scans/1").json()
    assert body["summary"]["pr_comments_posted"] == 3, body
    review = repo_gh.reviews[0]
    assert [c["line"] for c in review["comments"]] == [2]
    assert "app/a.py:6" in review["body"] and "app/a.py:10" in review["body"]
    assert comment_rows(db) == {
        ("app/a.py", 2, 100, None),
        ("app/a.py", 6, None, 1),
        ("app/a.py", 10, None, 1),
    }


def test_pr_comment_needs_exactly_one_github_id(user_client, repo_gh, inline, db):
    project_id = github_project(user_client, comments=True)
    start(user_client, project_id, diff_mode="PULL_REQUEST", pr_number=42)
    posted = db.scalar(select(PrComment))
    posted.github_review_id = 1  # now both ids are set
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()
    posted = db.scalar(select(PrComment))
    posted.github_comment_id = None  # now neither is set
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()


def test_revisions_scan(user_client, repo_gh, inline):
    project_id = github_project(user_client)
    response = start(
        user_client, project_id, diff_mode="REVISIONS", base="main", head="feature/refunds"
    )
    assert response.status_code == 201, response.text
    body = user_client.get(f"/api/projects/{project_id}/scans/1").json()
    assert body["status"] == "COMPLETED"
    assert body["source_context"] == "compare:main...feature/refunds"
    assert body["pr_number"] is None


@pytest.mark.parametrize(
    ("body", "status", "message"),
    [
        ({"diff_mode": "REVISIONS", "base": "main", "head": "main"}, 422, "must be different"),
        ({"diff_mode": "REVISIONS", "base": "main", "head": "nope"}, 422, "nope was not found"),
        ({"diff_mode": "PULL_REQUEST", "pr_number": 7}, 422, "#7 was not found"),
        ({"diff_mode": "PULL_REQUEST"}, 422, "Select a Pull Request"),
        ({}, 422, "Choose Pull Request or Revisions"),
    ],
)
def test_diff_validation(user_client, repo_gh, analysers, body, status, message):
    project_id = github_project(user_client)
    response = start(user_client, project_id, **body)
    assert response.status_code == status, response.text
    assert message in response.json()["detail"]["message"]
    # A missing ref never marks the GitHub connection invalid.
    assert user_client.get("/api/github/connection").json()["status"] == "CONNECTED"


def test_local_projects_have_no_diff_aware(user_client, analysers):
    from tests.outside_scope.integration.test_scans import upload_project

    project_id, _ = upload_project(user_client, {"app/a.py": BAD})
    response = start(user_client, project_id, diff_mode="REVISIONS", base="a", head="b")
    assert response.status_code == 422
    assert "GitHub projects only" in response.json()["detail"]["message"]
    options = user_client.get(f"/api/projects/{project_id}/scan-options").json()
    assert options["diff_aware_supported"] is False


# ------------------------------------------------- M6 Phase 2B: FR10.7 during a queued job


def test_installation_refused_while_scan_queued_fails_the_scan_and_changes_nothing(
    user_client, repo_gh, inline, db, monkeypatch
):
    """Table 2.20 "GitHub Authorization Invalid" (FR10.7): GitHub refuses the installation
    while a scan waits in the queue. The worker marks the connection Invalid and fails that
    scan with the reason; the project, the earlier scan and every finding stay as they were.
    The repository itself stays reachable, so this can't be a repository-access failure."""
    project_id = github_project(user_client)
    first = scan(user_client, project_id)
    assert first["status"] == "COMPLETED", first
    db.expire_all()
    findings_before = sorted((f.fingerprint, f.status) for f in db.scalars(select(Finding)).all())
    assert findings_before

    monkeypatch.setattr(scan_service, "_enqueue", lambda scan_id: None)  # stays queued
    queued = user_client.post(f"/api/projects/{project_id}/scans", json={"analysers": ["STATIC"]})
    assert queued.status_code == 201, queued.text
    second = user_client.get(f"/api/projects/{project_id}/scans/2").json()
    assert second["status"] == "QUEUED"

    repo_gh.installation_status = 401  # the installation call only (App credentials refused)
    session = new_unit_of_work()
    try:
        run_scan(session, queued.json()["id"])
    finally:
        session.close()

    db.expire_all()
    assert db.scalar(select(GitHubConnection)).status == "INVALID"
    failed = user_client.get(f"/api/projects/{project_id}/scans/2").json()
    assert failed["status"] == "FAILED", failed
    assert failed["failure_reason"].startswith("GitHub error: GitHub refused access")
    assert user_client.get(f"/api/projects/{project_id}").status_code == 200
    again = user_client.get(f"/api/projects/{project_id}/scans/1").json()
    assert (again["status"], again["summary"]) == (first["status"], first["summary"])
    assert sorted((f.fingerprint, f.status) for f in db.scalars(select(Finding)).all()) == (
        findings_before
    )
    assert db.scalar(select(Scan).where(Scan.scan_number == 2)).status == "FAILED"
    # E3.16: the user is asked to authorize again.
    assert user_client.get("/api/github/connection").json()["status"] == "INVALID"
    start_again = user_client.post(
        f"/api/projects/{project_id}/scans", json={"analysers": ["STATIC"]}
    )
    assert start_again.status_code == 409
    assert start_again.json()["detail"]["message"] == "GitHub authorization required."


def test_scan_retries_a_temporary_github_error_once(user_client, repo_gh, inline, db):
    """FR10.6: the zipball answers 503 once, then works; the scan completes (M6 Phase 5A)."""
    failures = {"zipball": 1}
    seen: list[str] = []

    def flaky(request: httpx.Request) -> httpx.Response:
        if "/zipball/" in request.url.path:
            seen.append(request.url.path)
            if failures["zipball"]:
                failures["zipball"] -= 1
                return httpx.Response(503, json={"message": "Service Unavailable"})
        return repo_gh(request)

    github.set_transport(httpx.MockTransport(flaky))
    project_id = github_project(user_client)
    result = scan(user_client, project_id)
    assert result["status"] == "COMPLETED", result
    assert len(seen) == 2


# ------------------------------------------------- M6 Phase 6A: PR listing and revisions


def test_pr_list_shows_only_open_prs_on_the_project_branch(user_client, repo_gh):
    """FR6.11: of an open PR into main, an open PR into develop and a closed PR into main,
    only the first is listed."""
    project_id = github_project(user_client)
    pulls = user_client.get(f"/api/projects/{project_id}/pull-requests")
    assert pulls.status_code == 200, pulls.text
    assert [p["number"] for p in pulls.json()] == [42]


def test_pr_list_needs_a_github_project_and_a_valid_connection(user_client, repo_gh, db):
    from tests.outside_scope.integration.test_scans import upload_project

    local_id, _ = upload_project(user_client, {"app/a.py": BAD})
    local = user_client.get(f"/api/projects/{local_id}/pull-requests")
    assert local.status_code == 422
    assert local.json()["detail"]["message"] == "Available for GitHub projects only."

    project_id = github_project(user_client)
    conn = db.scalar(select(GitHubConnection))
    conn.status = "INVALID"
    db.commit()
    invalid = user_client.get(f"/api/projects/{project_id}/pull-requests")
    assert invalid.status_code == 409
    assert invalid.json()["detail"]["message"] == "GitHub authorization required."


@pytest.mark.parametrize(
    ("number", "message"),
    [(44, "Pull Request #44 is not open."), (43, "Pull Request #43 does not target main.")],
)
def test_closed_pr_or_other_base_is_refused_at_start(
    user_client, repo_gh, analysers, db, number, message
):
    project_id = github_project(user_client)
    response = start(user_client, project_id, diff_mode="PULL_REQUEST", pr_number=number)
    assert response.status_code == 422
    assert response.json()["detail"]["message"] == message
    assert db.scalar(select(Scan)) is None


def test_revisions_must_resolve_to_different_commits(user_client, repo_gh, analysers, db):
    """FR6.12: `main` and main's head SHA are different names for one commit."""
    project_id = github_project(user_client)
    response = start(user_client, project_id, diff_mode="REVISIONS", base="main", head="a" * 40)
    assert response.status_code == 422
    assert response.json()["detail"] == {
        "code": "validation_error",
        "message": "Base and head point to the same commit.",
    }
    assert db.scalar(select(Scan)) is None


@pytest.mark.parametrize(
    ("base", "head", "missing"),
    [("nope", "feature/refunds", "nope"), ("main", "gone", "gone")],
)
def test_missing_base_or_head_is_refused(user_client, repo_gh, analysers, db, base, head, missing):
    project_id = github_project(user_client)
    response = start(user_client, project_id, diff_mode="REVISIONS", base=base, head=head)
    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "github_error"
    assert f"{missing} was not found" in response.json()["detail"]["message"]
    assert db.scalar(select(Scan)) is None


def test_missing_revision_creates_no_scan(user_client, repo_gh, analysers, db):
    project_id = github_project(user_client)
    start(user_client, project_id, diff_mode="REVISIONS", base="main", head="nope")
    start(user_client, project_id, diff_mode="REVISIONS", base="main", head="a" * 40)
    assert db.scalars(select(Scan)).all() == []
    assert user_client.get(f"/api/projects/{project_id}/scans/current").json() is None


def test_scan_uses_the_saved_shas_after_the_branch_moves(
    user_client, repo_gh, analysers, db, monkeypatch
):
    monkeypatch.setattr(scan_service, "_enqueue", lambda scan_id: None)  # stays queued
    project_id = github_project(user_client)
    response = start(
        user_client, project_id, diff_mode="REVISIONS", base="main", head="feature/refunds"
    )
    assert response.status_code == 201, response.text
    scan_id = response.json()["id"]
    repo_gh.shas["feature/refunds"] = "f" * 40  # someone pushes after the scan was queued
    repo_gh.paths.clear()

    session = new_unit_of_work()
    try:
        run_scan(session, scan_id)
    finally:
        session.close()
    body = user_client.get(f"/api/projects/{project_id}/scans/1").json()
    assert body["status"] == "COMPLETED", body
    assert body["head_revision"] == "b" * 40
    asked = [p.removeprefix(f"/repos/{REPO}") for p in repo_gh.paths if "/repos/" in p]
    assert f"/compare/{'a' * 40}...{'b' * 40}" in asked
    assert f"/zipball/{'b' * 40}" in asked
    assert not any("f" * 40 in p or p.startswith("/commits/") for p in asked)


# ------------------------------------------------- M6 Phase 6B: the change set (FR10.5)


def record_contexts(monkeypatch) -> list:
    contexts = []
    real_context = scan_workflow.AnalysisContext

    def record(**kwargs):
        contexts.append(real_context(**kwargs))
        return contexts[-1]

    monkeypatch.setattr(scan_workflow, "AnalysisContext", record)
    return contexts


def test_only_added_modified_and_renamed_python_files_are_analysed(
    user_client, repo_gh, inline, db, monkeypatch
):
    head = FILES["b" * 40]
    for path in ("app/new.py", "app/moved.py", "venv/tool.py", "app/copy.py"):
        monkeypatch.setitem(head, path, BAD)
    monkeypatch.delitem(head, "app/c.py")
    repo_gh.compare_files = [
        {"filename": "app/a.py", "status": "modified", "patch": PATCH},
        {"filename": "app/new.py", "status": "added", "patch": "@@ -0,0 +1,2 @@\n+a\n+b"},
        {"filename": "app/moved.py", "status": "renamed", "previous_filename": "app/c.py"},
        {"filename": "app/copy.py", "status": "copied", "previous_filename": "app/b.py"},
        {"filename": "app/b.py", "status": "unchanged"},
        {"filename": "app/old.py", "status": "removed"},
        {"filename": "venv/tool.py", "status": "added"},  # excluded
        {"filename": "README.md", "status": "modified"},
    ]
    contexts = record_contexts(monkeypatch)
    project_id = github_project(user_client)
    user_client.put(
        f"/api/projects/{project_id}/settings/exclusions",
        json={"exclusions": ["venv"], "pr_comments_enabled": False},
    )
    start(user_client, project_id, diff_mode="REVISIONS", base="main", head="feature/refunds")
    body = user_client.get(f"/api/projects/{project_id}/scans/1").json()
    assert body["status"] == "COMPLETED", body
    analysed = {"app/a.py", "app/copy.py", "app/moved.py", "app/new.py"}
    assert body["changed_file_count"] == 4
    [ctx] = contexts
    assert set(ctx.target_files) == analysed
    assert {f.file_path for f in db.scalars(select(Finding)).all()} == analysed


def test_no_changed_python_file_completes_without_analysis(
    user_client, repo_gh, inline, db, monkeypatch
):
    repo_gh.compare_files = [{"filename": "README.md", "status": "modified"}]
    contexts = record_contexts(monkeypatch)
    project_id = github_project(user_client)
    start(user_client, project_id, diff_mode="PULL_REQUEST", pr_number=42)
    body = user_client.get(f"/api/projects/{project_id}/scans/1").json()
    assert body["status"] == "COMPLETED_WITH_WARNINGS", body
    assert body["changed_file_count"] == 0
    assert [w["type"] for w in body["warnings"]] == ["NO_CHANGED_FILES"]
    assert [ctx.target_files for ctx in contexts] == [()]
    assert db.scalars(select(Finding)).all() == []


def test_too_many_changed_files_fails_the_scan(user_client, repo_gh, inline, db, monkeypatch):
    repo_gh.compare_files = [{"filename": f"app/m{i}.py", "status": "added"} for i in range(300)]
    contexts = record_contexts(monkeypatch)
    project_id = github_project(user_client)
    start(user_client, project_id, diff_mode="PULL_REQUEST", pr_number=42)
    body = user_client.get(f"/api/projects/{project_id}/scans/1").json()
    assert body["status"] == "FAILED"
    assert body["failure_reason"] == (
        "Too many changed files for a diff-aware scan: GitHub reports at most 300. Run a full scan."
    )
    assert body["current_stage"] == "PREPARING_SNAPSHOT"
    assert contexts == []  # no analysis, and no silent full scan
    assert db.scalars(select(Finding)).all() == []


def test_diff_scan_still_has_the_whole_repository_as_context(
    user_client, repo_gh, inline, monkeypatch
):
    """FR6.13: app/a.py changed and imports app/helpers.py, which did not change."""
    for sha in FILES:
        monkeypatch.setitem(FILES[sha], "app/helpers.py", b"def helper():\n    return 1\n")
    monkeypatch.setitem(FILES["b" * 40], "app/a.py", b"import app.helpers\n" + BAD)
    repo_gh.compare_files = [{"filename": "app/a.py", "status": "modified", "patch": PATCH}]
    contexts = record_contexts(monkeypatch)
    project_id = github_project(user_client)
    start(user_client, project_id, diff_mode="PULL_REQUEST", pr_number=42)
    body = user_client.get(f"/api/projects/{project_id}/scans/1").json()
    assert body["status"] == "COMPLETED", body
    [ctx] = contexts
    assert ctx.target_files == ("app/a.py",)
    assert "app/helpers.py" in ctx.index.by_path
    assert ("app.a", "app.helpers") in set(ctx.index.graph.edges)


# ------------------------------------------------- M6 Phase 7A: PR comments (FR5.22, FR17.8/9)


def comments_on(client, project_id, enabled: bool) -> None:
    r = client.put(
        f"/api/projects/{project_id}/settings/exclusions",
        json={"exclusions": [], "pr_comments_enabled": enabled},
    )
    assert r.status_code == 200, r.text


def statuses(db) -> list[tuple[int, str]]:
    db.expire_all()
    return sorted((f.id, f.status) for f in db.scalars(select(Finding)).all())


def test_full_scan_never_posts_comments(user_client, repo_gh, inline):
    project_id = github_project(user_client, comments=True)
    result = scan(user_client, project_id)
    assert result["status"] == "COMPLETED", result
    assert result["diff"] is None
    assert repo_gh.reviews == [] and repo_gh.issue_comments == []


def test_revision_scan_never_posts_comments(user_client, repo_gh, inline):
    project_id = github_project(user_client, comments=True)
    start(user_client, project_id, diff_mode="REVISIONS", base="main", head="feature/refunds")
    body = user_client.get(f"/api/projects/{project_id}/scans/1").json()
    assert body["status"] == "COMPLETED", body
    assert body["diff"]["pr_comments"] is False
    assert repo_gh.reviews == [] and repo_gh.issue_comments == []


def test_finding_on_an_unchanged_file_is_not_posted(user_client, repo_gh, inline, db):
    """app/b.py has an Open finding (from a full scan) but the PR doesn't change it."""
    project_id = github_project(user_client, comments=True)
    assert scan(user_client, project_id)["status"] == "COMPLETED"
    assert {f.file_path for f in db.scalars(select(Finding)).all()} == {"app/b.py"}
    start(user_client, project_id, diff_mode="PULL_REQUEST", pr_number=42)
    review = repo_gh.reviews[0]
    assert [c["path"] for c in review["comments"]] == ["app/a.py"]
    assert "app/b.py" not in review["body"]
    assert {path for path, *_ in comment_rows(db)} == {"app/a.py"}


def test_finding_on_an_unchanged_line_of_a_changed_file_is_not_posted(
    user_client, repo_gh, inline, db, monkeypatch
):
    """app/c.py's finding is on line 2; the PR only adds line 3. Nothing is eligible, so
    no review is posted at all."""
    monkeypatch.setitem(FILES["b" * 40], "app/c.py", BAD + b"x = 1\n")
    repo_gh.compare_files = [
        {"filename": "app/c.py", "status": "modified", "patch": "@@ -2,0 +3 @@\n+x = 1"}
    ]
    project_id = github_project(user_client, comments=True)
    start(user_client, project_id, diff_mode="PULL_REQUEST", pr_number=42)
    body = user_client.get(f"/api/projects/{project_id}/scans/1").json()
    assert body["status"] == "COMPLETED", body
    assert [(f.file_path, f.line_start) for f in db.scalars(select(Finding)).all()] == [
        ("app/c.py", 2)
    ]
    assert body["summary"]["pr_comments_posted"] == 0
    assert repo_gh.reviews == [] and db.scalar(select(PrComment)) is None


@pytest.mark.parametrize(
    "change",
    [
        {"filename": "app/a.py", "status": "modified"},
        {"filename": "app/a.py", "status": "renamed", "previous_filename": "app/old_a.py"},
    ],
    ids=["diff-too-large", "pure-rename"],
)
def test_changed_file_without_a_patch_is_analysed_and_skipped_with_a_warning(
    user_client, repo_gh, inline, db, change
):
    """GitHub leaves out ``patch`` when a file's diff is too large, and a pure rename has
    none. The file is still analysed (FR6.13), but no changed line is known, so none of its
    findings is eligible (FR17.8: "on a line changed in the Pull Request"): nothing is posted.
    The scan says why in its own warning (owner decision, 18 Dec 2026), which is not the
    FR17.9 failure warning, and no finding status changes."""
    repo_gh.compare_files = [change]
    project_id = github_project(user_client, comments=True)
    start(user_client, project_id, diff_mode="PULL_REQUEST", pr_number=42)
    body = user_client.get(f"/api/projects/{project_id}/scans/1").json()
    assert body["status"] == "COMPLETED_WITH_WARNINGS", body
    assert body["warnings"] == [
        {
            "type": "PR_COMMENTS_SKIPPED",
            "message": "1 finding not posted to #42: GitHub sent no line-level changes for "
            "app/a.py.",
        }
    ]
    assert body["changed_file_count"] == 1
    assert [(f.file_path, f.status) for f in db.scalars(select(Finding)).all()] == [
        ("app/a.py", "OPEN")
    ]
    assert body["summary"]["pr_comments_posted"] == 0
    assert repo_gh.reviews == [] and repo_gh.issue_comments == []
    assert db.scalar(select(PrComment)) is None


def test_skipped_and_posted_findings_in_one_scan(user_client, repo_gh, inline, db, monkeypatch):
    """One changed file has a diff and one hasn't: the first file's finding is posted, the
    second's is skipped with the warning, and there is no failure warning."""
    monkeypatch.setitem(FILES["b" * 40], "app/c.py", BAD)
    repo_gh.compare_files = [
        {"filename": "app/a.py", "status": "modified", "patch": PATCH},
        {"filename": "app/c.py", "status": "modified"},
    ]
    project_id = github_project(user_client, comments=True)
    start(user_client, project_id, diff_mode="PULL_REQUEST", pr_number=42)
    body = user_client.get(f"/api/projects/{project_id}/scans/1").json()
    assert body["summary"]["pr_comments_posted"] == 1
    assert [c["path"] for c in repo_gh.reviews[0]["comments"]] == ["app/a.py"]
    assert [w["type"] for w in body["warnings"]] == ["PR_COMMENTS_SKIPPED"]
    assert "app/c.py" in body["warnings"][0]["message"]
    assert "app/a.py" not in body["warnings"][0]["message"]


def test_only_open_findings_are_posted(user_client, repo_gh, inline, db, monkeypatch):
    monkeypatch.setitem(FILES["b" * 40], "app/a.py", THREE)
    repo_gh.compare_files = [{"filename": "app/a.py", "status": "modified", "patch": ALL_ADDED}]
    project_id = github_project(user_client)
    start(user_client, project_id, diff_mode="PULL_REQUEST", pr_number=42)
    ignored = db.scalars(select(Finding).where(Finding.line_start == 6)).one()
    ignored.status = "IGNORED"
    db.commit()
    comments_on(user_client, project_id, True)
    start(user_client, project_id, diff_mode="PULL_REQUEST", pr_number=42)
    review = repo_gh.reviews[0]
    assert sorted(c["line"] for c in review["comments"]) == [2, 10]
    assert {line for _, line, *_ in comment_rows(db)} == {2, 10}


def test_comment_failure_changes_no_finding_status(user_client, repo_gh, inline, db, monkeypatch):
    monkeypatch.setitem(FILES["b" * 40], "app/a.py", THREE)
    repo_gh.compare_files = [{"filename": "app/a.py", "status": "modified", "patch": ALL_ADDED}]
    project_id = github_project(user_client)
    start(user_client, project_id, diff_mode="PULL_REQUEST", pr_number=42)
    db.scalars(select(Finding).where(Finding.line_start == 6)).one().status = "IGNORED"
    db.commit()
    before = statuses(db)
    comments_on(user_client, project_id, True)
    repo_gh.review_status = 500
    start(user_client, project_id, diff_mode="PULL_REQUEST", pr_number=42)
    body = user_client.get(f"/api/projects/{project_id}/scans/2").json()
    assert body["status"] == "COMPLETED_WITH_WARNINGS", body
    assert [w["type"] for w in body["warnings"]] == ["PR_COMMENTS_FAILED"]
    assert statuses(db) == before
    assert db.scalar(select(PrComment)) is None


def test_invalid_connection_gives_a_warning_not_a_failure(
    user_client, repo_gh, inline, db, monkeypatch
):
    """The connection turns Invalid after the scan started and before it posts."""
    project_id = github_project(user_client, comments=True)
    invalid = type("Conn", (), {"status": "INVALID", "installation_id": 42})()
    monkeypatch.setattr(
        pr_comments,
        "github_connections",
        type("Repo", (), {"for_user": staticmethod(lambda uow, user_id: invalid)}),
    )
    start(user_client, project_id, diff_mode="PULL_REQUEST", pr_number=42)
    body = user_client.get(f"/api/projects/{project_id}/scans/1").json()
    assert body["status"] == "COMPLETED_WITH_WARNINGS", body
    assert body["warnings"][-1] == {
        "type": "PR_COMMENTS_FAILED",
        "message": "1 PR comment could not be posted to #42.",
    }
    assert repo_gh.reviews == []
    assert statuses(db) == [(f.id, "OPEN") for f in db.scalars(select(Finding)).all()]
    assert db.scalar(select(PrComment)) is None


def test_successful_comment_saves_scan_pr_and_ids(user_client, repo_gh, inline, db):
    project_id = github_project(user_client, comments=True)
    start(user_client, project_id, diff_mode="PULL_REQUEST", pr_number=42)
    scan_row = db.scalar(select(Scan))
    [row] = db.scalars(select(PrComment)).all()
    finding = db.get(Finding, row.finding_id)
    assert (row.scan_id, row.pr_number, row.project_id) == (scan_row.id, 42, project_id)
    assert (finding.file_path, finding.line_start) == ("app/a.py", 2)
    assert (row.github_comment_id is None) != (row.github_review_id is None)


def test_pr_comment_setting_is_saved_and_respected(user_client, repo_gh, inline):
    """MK5.4: the project setting decides; turning it off and on again takes effect."""
    project_id = github_project(user_client, comments=True)
    comments_on(user_client, project_id, False)
    settings = user_client.get(f"/api/projects/{project_id}/settings").json()
    assert settings["pr_comments_enabled"] is False
    start(user_client, project_id, diff_mode="PULL_REQUEST", pr_number=42)
    assert repo_gh.reviews == []
    comments_on(user_client, project_id, True)
    assert user_client.get(f"/api/projects/{project_id}/settings").json()["pr_comments_enabled"]
    start(user_client, project_id, diff_mode="PULL_REQUEST", pr_number=42)
    assert len(repo_gh.reviews) == 1


def test_successful_fallback_comment_is_not_a_warning(user_client, repo_gh, inline):
    project_id = github_project(user_client, comments=True)
    repo_gh.review_status = 422
    start(user_client, project_id, diff_mode="PULL_REQUEST", pr_number=42)
    body = user_client.get(f"/api/projects/{project_id}/scans/1").json()
    assert body["status"] == "COMPLETED", body
    assert body["warnings"] == []
    assert body["summary"]["pr_comments_posted"] == 1
    assert len(repo_gh.issue_comments) == 1


def test_reconciled_review_is_counted_once(user_client, repo_gh, inline, db):
    """The review POST times out after GitHub saved it; Phase 5B finds our review."""
    project_id = github_project(user_client, comments=True)

    def lost(request: httpx.Request) -> None:
        sent = json.loads(request.content)
        repo_gh.existing_reviews.append(
            {
                "id": 1,
                "user": {"login": "codeaudit-app[bot]"},
                "commit_id": sent["commit_id"],
                "body": sent["body"],
            }
        )
        raise httpx.ReadTimeout("timed out")

    repo_gh.on_review = lost
    start(user_client, project_id, diff_mode="PULL_REQUEST", pr_number=42)
    body = user_client.get(f"/api/projects/{project_id}/scans/1").json()
    assert body["status"] == "COMPLETED", body
    assert body["summary"]["pr_comments_posted"] == 1
    assert len(repo_gh.reviews) == 1
    rows = db.scalars(select(PrComment)).all()
    assert len(rows) == len({r.finding_id for r in rows}) == 1

    repo_gh.on_review = None
    start(user_client, project_id, diff_mode="PULL_REQUEST", pr_number=42)
    again = user_client.get(f"/api/projects/{project_id}/scans/2").json()
    assert again["summary"]["pr_comments_posted"] == 0
    assert len(repo_gh.reviews) == 1 and len(db.scalars(select(PrComment)).all()) == 1


def test_listed_findings_are_capped_with_a_more_line(user_client, repo_gh, inline, monkeypatch):
    """The body list stops with "…and N more" (our limit, not an SRS number)."""
    monkeypatch.setattr(pr_comments, "MAX_INLINE", 0)
    monkeypatch.setattr(pr_comments, "MAX_LISTED", 1)
    monkeypatch.setitem(FILES["b" * 40], "app/a.py", THREE)
    repo_gh.compare_files = [{"filename": "app/a.py", "status": "modified", "patch": ALL_ADDED}]
    project_id = github_project(user_client, comments=True)
    start(user_client, project_id, diff_mode="PULL_REQUEST", pr_number=42)
    review = repo_gh.reviews[0]
    assert review["comments"] == []
    assert "- …and 2 more. See the scan in CodeAudit." in review["body"]
