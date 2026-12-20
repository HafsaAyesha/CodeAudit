"""M6 end to end, across the module contracts (M6 Phase 8).

Each earlier phase tested one M6 contract. These tests chain them as the SDS sequences do, with
the real GitHub client against fakes, so the hand-overs between modules are checked together:

- test_github_project_from_scan_to_pull_request: SDS Figures 3.16, 3.18 and 3.19 for a GitHub
  project. M6 snapshots the branch head for the full scan, M4 generates and validates a fix on
  a snapshot of the scanned commit (not the moved branch), M4 approves it, M6 writes one branch
  and one Pull Request whose commit's parent is the scanned commit, and only M4 saves the one
  Delivery. Every job workspace is gone afterwards.
- test_change_set_feeds_the_incremental_index: SDS Figure 3.17 with FR10.5 and FR11.4. The M6
  change set of a Pull Request (modified, added, removed, renamed and excluded files) drives M7's
  targets and M5's saved-index update: removed files and the old path of a rename leave the
  index, unchanged files come from the saved index, and only added, modified and renamed Python
  files that are not excluded are analysed.
- test_validation_cancelled_by_a_new_version_still_removes_its_workspace: Table 2.20, Workflow
  Ended, on the cancellation path (FR3.19 cancels a running validation of the old version).

GitHub is never called for real; nothing here writes to a real repository.
"""

import httpx
import pytest
from sqlalchemy import func, select

from app.business.services.fixes import fixes as fixes_service
from app.business.transactions import new_unit_of_work
from app.business.workflows import fix_validation
from app.business.workflows import scan as scan_workflow
from app.persistence.database.models import Delivery, FixSuggestion, PrComment, Validation
from app.persistence.github import client as github
from tests.functional.repository_integration.test_github import gh  # noqa: F401  (fixture)
from tests.integration.repository_integration.test_m6_workspaces import dirs, leftover  # noqa: F401  (fixture)
from tests.outside_scope.integration.test_ai_fixes import add_key, fake, fix_inline  # noqa: F401  (fixtures)
from tests.outside_scope.integration.test_diff_scans import (  # noqa: F401  (fixture)
    FILES,
    PATCH,
    REPO,
    SHAS,
    github_project,
    repo_gh,
    start,
)
from tests.outside_scope.integration.test_scans import (  # noqa: F401  (fixtures)
    BAD,
    GOOD,
    analysers,
    inline,
    scan,
    upload_project,
)
from tests.outside_scope.integration.test_validation import (  # noqa: F401  (fixtures)
    GOOD_RUN,
    TWO,
    latest,
    validate,
    validate_inline,
)
from tests.unit.repository_integration.test_github_retry import NEW, FakeRepo

MAIN, HEAD = SHAS["main"], SHAS["feature/refunds"]
BRANCH = "codeaudit/fix-scan-1-unsafe-code-execution"


class WritableRepo(FakeRepo):
    """The write side of GitHub (branches, trees, commits, refs, Pull Requests, file reads),
    recording each commit it is asked to create."""

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.commits: list[dict] = []
        self.pull_bodies: list[dict] = []

    def _create(self, key: str, body: dict) -> httpx.Response:
        if key == "commit":
            self.commits.append(body)
        if key == "pull":
            self.pull_bodies.append(body)
        return super()._create(key, body)


class Router:
    """One GitHub: reads of the repository (commits, zipballs, compare, PR list, reviews) go to
    the diff-scan fake; branch checks, file reads and every write of fix delivery go to the
    writable repository."""

    def __init__(self, reads, writes: WritableRepo) -> None:
        self.reads, self.writes = reads, writes

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path.removeprefix(f"/repos/{REPO}")
        delivery = (
            path.startswith(("/git/", "/branches/", "/contents/"))
            or (path == "/pulls" and request.method == "POST")
            or (path == "/pulls" and "head" in request.url.params)
        )
        return self.writes(request) if delivery else self.reads(request)


@pytest.fixture
def one_github(repo_gh):  # noqa: F811
    writes = WritableRepo(REPO, base=MAIN, files={"app/b.py": BAD.decode()})
    github.set_transport(httpx.MockTransport(Router(repo_gh, writes)))
    return repo_gh, writes


def test_github_project_from_scan_to_pull_request(
    user_client,
    one_github,
    dirs,  # noqa: F811
    inline,  # noqa: F811
    fake,  # noqa: F811
    fix_inline,  # noqa: F811
    validate_inline,  # noqa: F811
    db,
):
    reads, writes = one_github
    project_id = github_project(user_client)

    # Full scan: M6 resolves the branch head once and snapshots it (FR10.3).
    first = scan(user_client, project_id)
    assert first["status"] == "COMPLETED", first
    assert first["head_revision"] == MAIN
    [item] = user_client.get(f"/api/projects/{project_id}/findings").json()["items"]
    assert (item["file_path"], item["line_start"]) == ("app/b.py", 2)

    # The branch moves on GitHub after the scan; everything below must keep to the scan.
    reads.shas["main"] = HEAD

    # M4 generates a fix on a snapshot of the scanned commit, validates and approves it.
    add_key(user_client)
    fake["GEMINI"].replies = [GOOD_RUN]
    assert (
        user_client.post(
            f"/api/projects/{project_id}/fixes", json={"finding_ids": [item["id"]]}
        ).status_code
        == 202
    )
    [card] = user_client.get(f"/api/projects/{project_id}/fixes").json()["items"]
    assert card["status"] == "READY", card
    assert validate(user_client, project_id, [card["id"]]).status_code == 202
    validation = latest(user_client, project_id)["validation"]
    assert validation["status"] == "COMPLETED", validation
    assert [f["verdict"] for f in validation["fixes"]] == ["PASSED"]
    approved = user_client.post(
        f"/api/projects/{project_id}/validations/{validation['id']}/approve",
        json={"fix_ids": [card["id"]]},
    )
    assert approved.status_code == 200, approved.text

    # M6 delivers: one branch from the scanned commit, one Pull Request on the project branch.
    response = user_client.post(
        f"/api/projects/{project_id}/deliveries",
        json={"type": "PULL_REQUEST", "branch_name": BRANCH, "pr_title": "Fix unsafe eval"},
    )
    assert response.status_code == 201, response.text
    assert (response.json()["pr_number"], response.json()["pr_url"]) == (
        5,
        f"https://github.com/{REPO}/pull/5",
    )
    assert [c["parents"] for c in writes.commits] == [[MAIN]]
    assert writes.refs == {BRANCH: NEW}
    assert (writes.posts("ref"), writes.posts("pull")) == (1, 1)
    assert [(b["head"], b["base"]) for b in writes.pull_bodies] == [(BRANCH, "main")]

    # Every snapshot was of the scanned commit, never of the moved branch.
    zipballs = [p.rsplit("/", 1)[1] for p in reads.paths if "/zipball/" in p]
    assert zipballs and set(zipballs) == {MAIN}

    # Only M4 saved the one Delivery and linked the fix; M6 saved nothing; no PR comment (a
    # full scan never posts, FR5.22); every job workspace is deleted (FR10.8).
    db.expire_all()
    [delivery] = db.scalars(select(Delivery)).all()
    assert (delivery.type, delivery.pr_number, delivery.branch_name) == ("PULL_REQUEST", 5, BRANCH)
    assert db.get(FixSuggestion, card["id"]).delivery_id == delivery.id
    assert db.scalar(select(func.count()).select_from(PrComment)) == 0
    assert leftover(dirs) == []


def test_change_set_feeds_the_incremental_index(
    user_client,
    repo_gh,  # noqa: F811
    dirs,  # noqa: F811
    inline,  # noqa: F811
    db,
    monkeypatch,
):
    """ATC-98."""
    indexes = []
    real_build = scan_workflow.build_index

    def record(*args, **kwargs):
        indexes.append(real_build(*args, **kwargs))
        return indexes[-1]

    monkeypatch.setattr(scan_workflow, "build_index", record)
    # The PR's head: a.py modified, b.py removed, c.py renamed to d.py, e.py added, and an
    # added file under an excluded folder.
    monkeypatch.setitem(
        FILES,
        HEAD,
        {
            "app/a.py": BAD,
            "app/d.py": GOOD,
            "app/e.py": BAD,
            "vendor/x.py": BAD,
        },
    )
    repo_gh.compare_files = [
        {"filename": "app/a.py", "status": "modified", "patch": PATCH},
        {"filename": "app/b.py", "status": "removed", "patch": "@@ -1,2 +0,0 @@\n-x\n-y"},
        {"filename": "app/d.py", "status": "renamed", "previous_filename": "app/c.py"},
        {"filename": "app/e.py", "status": "added", "patch": "@@ -0,0 +1,2 @@\n+a\n+b"},
        {"filename": "vendor/x.py", "status": "added", "patch": "@@ -0,0 +1,2 @@\n+a\n+b"},
        {"filename": "README.md", "status": "modified", "patch": "@@ -1 +1 @@\n-a\n+b"},
    ]
    project_id = github_project(user_client)
    saved = user_client.put(
        f"/api/projects/{project_id}/settings/exclusions",
        json={"exclusions": ["vendor/**"], "pr_comments_enabled": False},
    )
    assert saved.status_code == 200, saved.text
    assert scan(user_client, project_id)["status"] == "COMPLETED"  # saves the index at MAIN

    start(user_client, project_id, diff_mode="PULL_REQUEST", pr_number=42)
    body = user_client.get(f"/api/projects/{project_id}/scans/2").json()
    assert body["status"] == "COMPLETED", body
    assert (body["base_revision"], body["head_revision"]) == (MAIN, HEAD)

    full, incremental = indexes
    assert sorted(full.by_path) == ["app/a.py", "app/b.py", "app/c.py"]
    # M5's update from the M6 change set: the removed file and the rename's old path are gone,
    # the excluded file never enters, and the whole repository stays as context (FR11.4).
    assert sorted(incremental.by_path) == ["app/a.py", "app/d.py", "app/e.py"]
    assert sorted(incremental.reindexed) == ["app/a.py", "app/d.py", "app/e.py"]
    # M7 analyses only added, modified and renamed Python files that are not excluded (FR6.13).
    assert body["changed_file_count"] == 3
    reported = {
        i["file_path"]
        for i in user_client.get(f"/api/projects/{project_id}/findings").json()["items"]
        if i["status"] == "OPEN"
    }
    assert "vendor/x.py" not in reported
    assert {"app/a.py", "app/e.py"} <= reported
    assert leftover(dirs) == []


def test_validation_cancelled_by_a_new_version_still_removes_its_workspace(
    user_client,
    dirs,  # noqa: F811
    inline,  # noqa: F811
    fake,  # noqa: F811
    fix_inline,  # noqa: F811
    validate_inline,  # noqa: F811
    db,
    monkeypatch,
):
    """FR3.19: a new version cancels unfinished validations of the old one. A validation that
    is already running when that happens still deletes its workspace when it ends (FR10.8)."""
    add_key(user_client)
    fake["GEMINI"].replies = [GOOD_RUN]
    project_id, repo_id = upload_project(user_client, {"app/a.py": TWO})
    scan(user_client, project_id)
    items = user_client.get(f"/api/projects/{project_id}/findings").json()["items"]
    first = min(items, key=lambda i: i["line_start"])
    user_client.post(f"/api/projects/{project_id}/fixes", json={"finding_ids": [first["id"]]})
    [card] = [
        c
        for c in user_client.get(f"/api/projects/{project_id}/fixes").json()["items"]
        if c["status"] == "READY"
    ]

    real_stage = fix_validation._stage
    seen = {}

    def stage(uow, v, name):
        real_stage(uow, v, name)
        if name == "APPLYING":  # the snapshot exists; the upload's cancellation lands now
            seen["workspaces"] = leftover(dirs)
            other = new_unit_of_work()
            try:
                fixes_service.cancel_for_new_version(other, repo_id)
                other.commit()
            finally:
                other.close()

    monkeypatch.setattr(fix_validation, "_stage", stage)
    assert validate(user_client, project_id, [card["id"]]).status_code == 202
    assert len(seen["workspaces"]) == 1  # the running validation had its own workspace
    assert leftover(dirs) == []  # and it was deleted when the workflow ended
    # The run's final status belongs to M4. Found here (18 Dec 2026): the worker finishes and
    # saves COMPLETED over the cancellation; recorded for M4 in docs/test-report.md.
    db.expire_all()
    assert db.scalar(select(func.count()).select_from(Validation)) == 1
