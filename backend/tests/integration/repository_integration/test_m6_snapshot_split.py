"""M6 Phase 4A: snapshot preparation (M6) apart from target selection (M7).

Every caller of ``snapshot.prepare`` (scan, fix generation, fix validation) calls
``select_targets`` right after it, inside the block that cleans the workspace. These tests show
that an FR12.3 limit failure still deletes the workspace, that a ``prepare`` failure needs no
cleanup from the caller, and that the revision each caller uses is unchanged."""

from pathlib import Path

import pytest
from sqlalchemy import select

from app.core.config import get_settings
from app.persistence.database.models import FixSuggestion, LocalRepository, Scan, Validation
from app.persistence.github import client as github
from tests.functional.repository_integration.test_github import gh  # noqa: F401  (fixture)
from tests.outside_scope.integration.test_ai_fixes import (  # noqa: F401  (fixtures)
    BAD,
    add_key,
    fake,
    fix_inline,
    fix_queued,
)
from tests.outside_scope.integration.test_diff_scans import github_project, repo_gh, start  # noqa: F401
from tests.outside_scope.integration.test_scans import (  # noqa: F401  (fixtures)
    analysers,
    inline,
    new_version,
    scan,
    upload_project,
)
from tests.outside_scope.integration.test_validation import TWO, validate, validate_inline  # noqa: F401

TWO_FILES = {"app/a.py": TWO, "app/b.py": b"x = 1\n"}
LIMIT_MESSAGE = "The repository has 2 Python files after exclusions; the limit is 1."
MISSING = "The local repository archive is missing."


@pytest.fixture
def workspaces(monkeypatch, tmp_path) -> Path:
    root = tmp_path / "workspaces"
    monkeypatch.setattr(get_settings(), "workspace_dir", str(root))
    return root


def leftover(root: Path) -> list[str]:
    return sorted(p.name for p in root.glob("scan-*")) if root.exists() else []


def _project_with_ready_fix(client):
    add_key(client)
    project_id, repo_id = upload_project(client, TWO_FILES)
    scan(client, project_id)
    items = client.get(f"/api/projects/{project_id}/findings").json()["items"]
    response = client.post(
        f"/api/projects/{project_id}/fixes", json={"finding_ids": [items[0]["id"]]}
    )
    assert response.status_code == 202, response.text
    return project_id, repo_id, items


# ------------------------------------------------------------------ limit failure cleans up


def test_limit_failure_still_cleans_the_workspace_for_a_scan(
    user_client, inline, workspaces, monkeypatch
):
    project_id, _ = upload_project(user_client, TWO_FILES)  # 2 files pass the upload check
    monkeypatch.setattr(get_settings(), "upload_max_python_files", 1)
    result = scan(user_client, project_id)
    assert result["status"] == "FAILED"
    assert result["failure_reason"] == LIMIT_MESSAGE
    assert workspaces.exists()  # a workspace was made, then removed
    assert leftover(workspaces) == []


def test_limit_failure_still_cleans_the_workspace_for_fix_generation(
    user_client, fake, inline, fix_inline, workspaces, monkeypatch, db
):
    add_key(user_client)
    project_id, _ = upload_project(user_client, TWO_FILES)
    scan(user_client, project_id)
    items = user_client.get(f"/api/projects/{project_id}/findings").json()["items"]
    monkeypatch.setattr(get_settings(), "upload_max_python_files", 1)
    response = user_client.post(
        f"/api/projects/{project_id}/fixes", json={"finding_ids": [items[0]["id"]]}
    )
    assert response.status_code == 202, response.text
    db.expire_all()
    suggestion = db.scalar(select(FixSuggestion))
    assert suggestion.status == "FAILED"
    assert suggestion.failure_reason == f"The scanned code could not be prepared: {LIMIT_MESSAGE}"
    assert leftover(workspaces) == []


def test_limit_failure_still_cleans_the_workspace_for_a_validation(
    user_client, fake, inline, fix_inline, validate_inline, workspaces, monkeypatch, db
):
    project_id, _, _ = _project_with_ready_fix(user_client)
    card = user_client.get(f"/api/projects/{project_id}/fixes").json()["items"][0]
    assert card["status"] == "READY", card
    monkeypatch.setattr(get_settings(), "upload_max_python_files", 1)
    response = validate(user_client, project_id, [card["id"]])
    assert response.status_code in (201, 202), response.text
    db.expire_all()
    v = db.scalar(select(Validation))
    assert v.status == "FAILED"
    assert v.failure_reason == f"The scanned code could not be prepared: {LIMIT_MESSAGE}"
    assert leftover(workspaces) == []


# ------------------------------------------------------------------ prepare failure


def test_prepare_failure_needs_no_caller_cleanup(
    user_client, fake, inline, fix_inline, validate_inline, workspaces, db
):
    """prepare() removes its own workspace; no caller cleans an unassigned snapshot
    (a NameError or AttributeError would show as "Internal error: ...")."""
    project_id, repo_id, items = _project_with_ready_fix(user_client)
    card = user_client.get(f"/api/projects/{project_id}/fixes").json()["items"][0]
    assert card["status"] == "READY", card
    repo = db.get(LocalRepository, repo_id)
    repo.archive_path = None
    db.commit()

    assert len(items) == 2
    response = user_client.post(
        f"/api/projects/{project_id}/fixes", json={"finding_ids": [items[1]["id"]]}
    )
    assert response.status_code == 202, response.text
    db.expire_all()
    newest = db.scalars(select(FixSuggestion).order_by(FixSuggestion.id.desc())).first()
    assert newest.status == "FAILED"
    assert newest.failure_reason == f"The scanned code could not be prepared: {MISSING}"

    response = validate(user_client, project_id, [card["id"]])
    assert response.status_code in (201, 202), response.text
    db.expire_all()
    v = db.scalar(select(Validation))
    assert v.status == "FAILED"
    assert v.failure_reason == f"The scanned code could not be prepared: {MISSING}"

    failed_scan = scan(user_client, project_id)
    assert failed_scan["status"] == "FAILED"
    assert failed_scan["failure_reason"] == MISSING
    assert leftover(workspaces) == []


# ------------------------------------------------------------------ revisions unchanged


@pytest.fixture
def recorded_github(monkeypatch):
    calls: dict[str, list] = {"branch_head": [], "download": []}
    real_head, real_download = github.branch_head, github.download_zipball

    def branch_head(installation_id, full_name, branch):
        calls["branch_head"].append(branch)
        return real_head(installation_id, full_name, branch)

    def download_zipball(installation_id, full_name, ref, dest, limit):
        calls["download"].append(ref)
        return real_download(installation_id, full_name, ref, dest, limit)

    monkeypatch.setattr(github, "branch_head", branch_head)
    monkeypatch.setattr(github, "download_zipball", download_zipball)
    return calls


def test_full_github_scan_resolves_the_branch_head_once(
    user_client, repo_gh, inline, recorded_github, db
):
    project_id = github_project(user_client)
    result = scan(user_client, project_id)
    assert result["status"] == "COMPLETED", result
    assert recorded_github["branch_head"] == ["main"]
    assert recorded_github["download"] == ["a" * 40]
    assert db.scalar(select(Scan.head_revision)) == "a" * 40


def test_diff_aware_scan_uses_the_saved_head_sha(user_client, repo_gh, inline, recorded_github, db):
    project_id = github_project(user_client)
    response = start(user_client, project_id, diff_mode="PULL_REQUEST", pr_number=42)
    assert response.status_code == 201, response.text
    body = user_client.get(f"/api/projects/{project_id}/scans/1").json()
    assert body["status"] == "COMPLETED", body
    assert recorded_github["branch_head"] == []  # the head was resolved when the scan started
    assert recorded_github["download"] == ["b" * 40]


def test_validation_uses_the_scanned_commit(
    user_client, repo_gh, inline, fake, fix_inline, validate_inline, recorded_github, db
):
    add_key(user_client)
    project_id = github_project(user_client)
    assert scan(user_client, project_id)["head_revision"] == "a" * 40
    items = user_client.get(f"/api/projects/{project_id}/findings").json()["items"]
    user_client.post(f"/api/projects/{project_id}/fixes", json={"finding_ids": [items[0]["id"]]})
    card = user_client.get(f"/api/projects/{project_id}/fixes").json()["items"][0]
    assert card["status"] == "READY", card
    recorded_github["branch_head"].clear()
    recorded_github["download"].clear()

    response = validate(user_client, project_id, [card["id"]])
    assert response.status_code in (201, 202), response.text
    assert recorded_github["branch_head"] == []
    assert recorded_github["download"] == ["a" * 40]
    db.expire_all()
    assert db.scalar(select(Validation)).status != "FAILED"


def test_local_project_uses_its_latest_uploaded_version(user_client, inline):
    project_id, repo_id = upload_project(user_client, {"app/a.py": BAD})
    assert scan(user_client, project_id)["head_revision"] == "v1"
    new_version(user_client, repo_id, {"app/a.py": BAD, "app/b.py": b"x = 1\n"})
    assert scan(user_client, project_id)["head_revision"] == "v2"
