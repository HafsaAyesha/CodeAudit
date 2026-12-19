"""Fix validation (MK9.2, FR9.7 to FR9.13, FR18.4, FR18.5) and delivery (FR9.14 to FR9.19)."""

import hashlib
import subprocess

import pytest
from sqlalchemy import select

from app.business.services.fixes import validations as validation_service
from app.business.services.fixes.apply import ApplyError, apply_to_file
from app.business.transactions import new_unit_of_work
from app.business.workflows.fix_validation import run_validation
from app.persistence.database.models import (
    Delivery,
    FixSuggestion,
    GitHubConnection,
    LocalRepository,
    Project,
    Scan,
    Validation,
)
from app.persistence.github import client as github
from app.persistence.storage.file_store import get_store
from tests.outside_scope.integration.test_ai_fixes import (  # noqa: F401  (fixtures)
    add_key,
    fake,
    fix_inline,
    fix_queued,
)
from tests.outside_scope.integration.test_scans import (  # noqa: F401  (fixtures)
    analysers,
    inline,
    new_version,
    scan,
    upload_project,
)

TWO = b"import os\n\n\ndef run(x):\n    return eval(x)\n\n\ndef other(y):\n    return eval(y)\n"
SAME_FUNCTION = b"def run(x, y):\n    a = eval(x)\n    b = eval(y)\n    return a + b\n"


def answer(code: str) -> str:
    return f"<explanation>Safer.</explanation>\n<code>\n{code}\n</code>"


@pytest.fixture
def validate_inline(monkeypatch):
    def run(validation_id: int) -> None:
        session = new_unit_of_work()
        try:
            run_validation(session, validation_id)
        finally:
            session.close()

    monkeypatch.setattr(validation_service, "_enqueue", run)


@pytest.fixture
def validate_queued(monkeypatch):
    monkeypatch.setattr(validation_service, "_enqueue", lambda vid: None)


def setup(client, fake, files=None, replies=()):
    add_key(client)
    fake["GEMINI"].replies = list(replies)
    project_id, repo_id = upload_project(client, files or {"app/a.py": TWO})
    scan(client, project_id)
    items = client.get(f"/api/projects/{project_id}/findings").json()["items"]
    items.sort(key=lambda i: i["line_start"])
    response = client.post(
        f"/api/projects/{project_id}/fixes", json={"finding_ids": [i["id"] for i in items]}
    )
    assert response.status_code == 202, response.text
    cards = client.get(f"/api/projects/{project_id}/fixes").json()["items"]
    cards.sort(key=lambda c: c["finding"]["line_start"])
    return project_id, repo_id, cards


def validate(client, project_id, ids):
    return client.post(f"/api/projects/{project_id}/validations", json={"fix_ids": ids})


def latest(client, project_id):
    return client.get(f"/api/projects/{project_id}/validations/latest").json()


GOOD_RUN = answer("def run(x):\n    return int(x)")
GOOD_OTHER = answer("def other(y):\n    return int(y)")


def test_passed_fixes_are_approved_and_delivered_as_patch(
    user_client, fake, inline, fix_inline, validate_inline, db, tmp_path
):
    project_id, _, cards = setup(user_client, fake, replies=[GOOD_RUN, GOOD_OTHER])
    assert [c["status"] for c in cards] == ["READY", "READY"]
    response = validate(user_client, project_id, [c["id"] for c in cards])
    assert response.status_code == 202, response.text

    body = latest(user_client, project_id)
    v = body["validation"]
    assert v["status"] == "COMPLETED" and v["current_stage"] == "DONE"
    assert [f["verdict"] for f in v["fixes"]] == ["PASSED", "PASSED"]
    assert all(f["target_resolved"] and f["new_findings"] == [] for f in v["fixes"])
    assert body["delivery_summary"]["fix_ids"] == []  # nothing approved yet

    approved = user_client.post(
        f"/api/projects/{project_id}/validations/{v['id']}/approve",
        json={"fix_ids": [c["id"] for c in cards]},
    )
    assert approved.status_code == 200, approved.text
    summary = approved.json()["delivery_summary"]
    assert summary["type"] == "PATCH"
    assert summary["files"] == [{"file": "app/a.py", "added": 2, "removed": 2}]
    assert summary["file_name"] == "inventory-api_scan-1_fixes.patch"

    created = user_client.post(f"/api/projects/{project_id}/deliveries", json={"type": "PATCH"})
    assert created.status_code == 201, created.text
    delivery = created.json()
    patch = user_client.get(f"/api/projects/{project_id}/deliveries/{delivery['id']}/patch")
    assert patch.status_code == 200
    assert "inventory-api_scan-1_fixes.patch" in patch.headers["content-disposition"]

    # The patch applies cleanly to the scanned version with git apply.
    (tmp_path / "app").mkdir()
    (tmp_path / "app/a.py").write_bytes(TWO)
    (tmp_path / "fix.patch").write_text(patch.text)
    subprocess.run(["git", "apply", "fix.patch"], cwd=tmp_path, check=True)
    result = (tmp_path / "app/a.py").read_text()
    assert "eval" not in result and "int(y)" in result

    cards = user_client.get(f"/api/projects/{project_id}/fixes").json()["items"]
    assert all(c["delivered"] and c["verdict"] == "PASSED" for c in cards)
    # Delivered fixes cannot be changed or delivered again.
    again = user_client.post(f"/api/projects/{project_id}/fixes/{cards[0]['id']}/regenerate")
    assert again.status_code == 409
    assert (
        user_client.post(f"/api/projects/{project_id}/deliveries", json={"type": "PATCH"})
    ).status_code == 422


def test_new_finding_in_changed_code_fails_that_fix_only(
    user_client, fake, inline, fix_inline, validate_inline
):
    # The first fix moves eval() to a new line: its target is gone, but a new finding
    # appears inside its changed lines.
    bad = answer("def run(x):\n    value = x\n    return eval(value)")
    project_id, _, cards = setup(user_client, fake, replies=[bad, GOOD_OTHER])
    validate(user_client, project_id, [c["id"] for c in cards])
    fixes = {f["fix_id"]: f for f in latest(user_client, project_id)["validation"]["fixes"]}
    first, second = fixes[cards[0]["id"]], fixes[cards[1]["id"]]
    assert first["verdict"] == "VALIDATION_FAILED"
    assert first["new_findings"][0]["rule_id"] == "CA-SEC-001"
    assert first["new_findings"][0]["line"] == 6
    assert "1 new finding" in first["verdict_reason"]
    assert second["verdict"] == "PASSED"

    v = latest(user_client, project_id)["validation"]
    refused = user_client.post(
        f"/api/projects/{project_id}/validations/{v['id']}/approve",
        json={"fix_ids": [cards[0]["id"]]},
    )
    assert refused.status_code == 422
    assert refused.json()["detail"]["message"] == "Only passed fixes can be approved."


def test_unresolved_target_fails(user_client, fake, inline, fix_inline, validate_inline):
    # Only a comment changes, so the finding is still reported on the same line.
    same = answer("def run(x):\n    # evaluated on purpose\n    return eval(x)")
    project_id, _, cards = setup(user_client, fake, {"app/a.py": TWO[:42]}, replies=[same])
    validate(user_client, project_id, [cards[0]["id"]])
    fix = latest(user_client, project_id)["validation"]["fixes"][0]
    assert fix["verdict"] == "VALIDATION_FAILED"
    assert fix["target_resolved"] is False
    assert fix["verdict_reason"].startswith("Target finding still reported")


def test_overlapping_fixes_cannot_be_validated_together(
    user_client, fake, inline, fix_inline, validate_queued
):
    two = answer("def run(x, y):\n    a = int(x)\n    b = eval(y)\n    return a + b")
    project_id, _, cards = setup(user_client, fake, {"app/a.py": SAME_FUNCTION}, replies=[two, two])
    response = validate(user_client, project_id, [c["id"] for c in cards])
    assert response.status_code == 422
    assert response.json()["detail"]["message"] == "These fixes change the same lines."
    assert validate(user_client, project_id, [cards[0]["id"]]).status_code == 202
    # One validation at a time.
    assert validate(user_client, project_id, [cards[1]["id"]]).status_code == 409


def test_rejected_fix_cannot_be_validated(user_client, fake, inline, fix_inline, validate_queued):
    project_id, _, cards = setup(user_client, fake, replies=[GOOD_RUN, GOOD_OTHER])
    user_client.post(f"/api/projects/{project_id}/fixes/{cards[0]['id']}/reject")
    response = validate(user_client, project_id, [cards[0]["id"]])
    assert response.status_code == 422


def test_new_version_cancels_queued_validation(
    user_client, fake, inline, fix_inline, validate_queued, db
):
    project_id, repo_id, cards = setup(user_client, fake, replies=[GOOD_RUN, GOOD_OTHER])
    validate(user_client, project_id, [cards[0]["id"]])
    new_version(user_client, repo_id, {"app/a.py": TWO})
    v = db.scalar(select(Validation))
    assert v.status == "FAILED" and "new version" in v.failure_reason


def test_project_with_generating_fix_cannot_be_deleted(user_client, fake, inline, fix_queued):
    add_key(user_client)
    project_id, _ = upload_project(user_client, {"app/a.py": TWO})
    scan(user_client, project_id)
    items = user_client.get(f"/api/projects/{project_id}/findings").json()["items"]
    user_client.post(f"/api/projects/{project_id}/fixes", json={"finding_ids": [items[0]["id"]]})
    assert user_client.delete(f"/api/projects/{project_id}").status_code == 409
    # The header flag is about scans only, so Start Scan stays available.
    assert user_client.get(f"/api/projects/{project_id}").json()["has_active_work"] is False


# ------------------------------------------------------------------ Pull Request delivery


@pytest.fixture
def as_github(db):
    """Turn a scanned local project into a GitHub one, so delivery uses the PR path."""

    def convert(project_id: int) -> None:
        p = db.get(Project, project_id)
        p.source_type = "GITHUB"
        p.github_repo_full_name = "acme/payments"
        p.branch = "main"
        p.local_repository_id = None
        db.add(
            GitHubConnection(
                user_id=p.user_id,
                installation_id=42,
                account_login="acme",
                account_type="ORGANIZATION",
                status="CONNECTED",
            )
        )
        db.commit()

    return convert


def granted(installation_id, full_name, repo_id=None):
    """The installation grants the repository (FR3.12 access check)."""
    return github.Repo(1, full_name, full_name.split("/")[1], True, "main", None)


def test_pull_request_delivery(
    user_client, fake, inline, fix_inline, validate_inline, as_github, monkeypatch, db
):
    project_id, _, cards = setup(user_client, fake, replies=[GOOD_RUN, GOOD_OTHER])
    validate(user_client, project_id, [cards[0]["id"]])
    v = latest(user_client, project_id)["validation"]
    user_client.post(
        f"/api/projects/{project_id}/validations/{v['id']}/approve",
        json={"fix_ids": [cards[0]["id"]]},
    )
    as_github(project_id)

    branches = {"main"}
    created: dict = {}
    monkeypatch.setattr(github, "ensure_repository", granted)
    monkeypatch.setattr(github, "branch_exists", lambda inst, repo, name: name in branches)
    monkeypatch.setattr(github, "file_at", lambda inst, repo, path, ref: TWO.decode())

    def create(inst, repo, sha, base, branch, title, body, files, message):
        created.update(sha=sha, base=base, branch=branch, title=title, body=body, files=files)
        return github.CreatedPull(47, "https://github.com/acme/payments/pull/47")

    monkeypatch.setattr(github, "create_fix_pull_request", create)

    summary = latest(user_client, project_id)["delivery_summary"]
    assert summary["type"] == "PULL_REQUEST" and summary["target_branch"] == "main"
    assert summary["branch_name"] == "codeaudit/fix-scan-1-unsafe-code-execution"
    assert summary["pr_title"].startswith("CodeAudit: fix ")

    exists = user_client.get(f"/api/projects/{project_id}/branch-exists", params={"name": "main"})
    assert exists.json() == {"exists": True}
    taken = user_client.post(
        f"/api/projects/{project_id}/deliveries",
        json={"type": "PULL_REQUEST", "branch_name": "main", "pr_title": "Fix"},
    )
    assert taken.status_code == 409
    assert taken.json()["detail"]["message"] == "Branch already exists."

    response = user_client.post(
        f"/api/projects/{project_id}/deliveries",
        json={
            "type": "PULL_REQUEST",
            "branch_name": summary["branch_name"],
            "pr_title": summary["pr_title"],
        },
    )
    assert response.status_code == 201, response.text
    assert response.json()["pr_number"] == 47
    assert created["base"] == "main" and created["sha"] == "v1"
    assert "return int(x)" in created["files"]["app/a.py"]
    assert "return eval(y)" in created["files"]["app/a.py"]  # only the approved fix
    assert "does not prove" in created["body"]
    assert db.scalar(select(Delivery)).pr_url.endswith("/pull/47")


def test_github_error_keeps_fixes_approved(
    user_client, fake, inline, fix_inline, validate_inline, as_github, monkeypatch, db
):
    project_id, _, cards = setup(user_client, fake, replies=[GOOD_RUN, GOOD_OTHER])
    validate(user_client, project_id, [cards[0]["id"]])
    v = latest(user_client, project_id)["validation"]
    user_client.post(
        f"/api/projects/{project_id}/validations/{v['id']}/approve",
        json={"fix_ids": [cards[0]["id"]]},
    )
    as_github(project_id)
    monkeypatch.setattr(github, "ensure_repository", granted)
    monkeypatch.setattr(github, "branch_exists", lambda *a: False)
    monkeypatch.setattr(github, "file_at", lambda *a: TWO.decode())

    def boom(*a):
        raise github.GitHubError("GitHub could not open the pull request (HTTP 500).", 502)

    monkeypatch.setattr(github, "create_fix_pull_request", boom)
    response = user_client.post(
        f"/api/projects/{project_id}/deliveries",
        json={"type": "PULL_REQUEST", "branch_name": "codeaudit/x", "pr_title": "Fix"},
    )
    assert response.status_code == 502
    assert "open the pull request" in response.json()["detail"]["message"]
    db.expire_all()
    s = db.get(FixSuggestion, cards[0]["id"])
    assert s.approved and s.delivery_id is None


# ------------------------------------------------------------------ applying fixes


def edit(start, end, code, imports=(), after=0):
    return {
        "file": "m.py",
        "start_line": start,
        "end_line": end,
        "replacement": code,
        "imports": list(imports),
        "import_after_line": after,
    }


def test_apply_merges_fixes_and_imports():
    src = "import sys\n\n\ndef a():\n    return 1\n\n\ndef b():\n    return 2\n"
    change = apply_to_file(
        "m.py",
        src,
        [
            (2, edit(8, 9, "def b():\n    x = 2\n    return x", ["import os"], 1)),
            (1, edit(4, 5, "def a():\n    return os.sep", ["import os"], 1)),
        ],
    )
    assert change.after.count("import os") == 1
    assert change.ranges == {1: (5, 6), 2: (9, 11)}
    assert change.import_lines == (2, 2)
    assert change.owners(10) == [2] and change.owners(2) == [1]
    assert change.owners(4) == []


def test_apply_rejects_overlap_and_out_of_range():
    src = "def a():\n    return 1\n"
    with pytest.raises(ApplyError, match="same lines"):
        apply_to_file("m.py", src, [(1, edit(1, 2, "pass")), (2, edit(2, 2, "    pass"))])
    with pytest.raises(ApplyError, match="could not be applied"):
        apply_to_file("m.py", src, [(1, edit(3, 4, "x = 1"))])


def test_create_fix_pull_request_uses_a_new_branch(monkeypatch):
    import json

    import httpx

    calls: list[tuple[str, str, dict | None]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content) if request.content else None
        calls.append((request.method, request.url.path, body))
        path = request.url.path
        if path.endswith("/git/commits/abc123"):
            return httpx.Response(200, json={"sha": "abc123", "tree": {"sha": "tree0"}})
        if path.endswith("/git/trees"):
            return httpx.Response(201, json={"sha": "tree1"})
        if path.endswith("/git/commits"):
            return httpx.Response(201, json={"sha": "commit1"})
        if path.endswith("/git/refs"):
            return httpx.Response(201, json={"ref": "refs/heads/codeaudit/x"})
        if path.endswith("/pulls"):
            return httpx.Response(
                201, json={"number": 5, "html_url": "https://github.com/acme/r/pull/5"}
            )
        return httpx.Response(404)

    monkeypatch.setattr(github, "installation_token", lambda inst: "t")
    github.set_transport(httpx.MockTransport(handler))
    try:
        pr = github.create_fix_pull_request(
            1,
            "acme/r",
            "abc123",
            "main",
            "codeaudit/x",
            "Title",
            "Body",
            {"a.py": "x = 1\n"},
            "msg",
        )
    finally:
        github.set_transport(None)
    assert (pr.number, pr.url) == (5, "https://github.com/acme/r/pull/5")
    tree = next(c for c in calls if c[1].endswith("/git/trees"))[2]
    assert tree["base_tree"] == "tree0" and tree["tree"][0]["path"] == "a.py"
    commit = next(c for c in calls if c[1].endswith("/git/commits") and c[0] == "POST")[2]
    assert commit["parents"] == ["abc123"]
    ref = next(c for c in calls if c[1].endswith("/git/refs"))[2]
    assert ref == {"ref": "refs/heads/codeaudit/x", "sha": "commit1"}
    pull = next(c for c in calls if c[1].endswith("/pulls"))[2]
    assert pull["head"] == "codeaudit/x" and pull["base"] == "main"


# ------------------------------------------------- M6 Phase 7B: fix delivery (FR9.15 to FR9.19)


def approve_first(client, fake, as_github=None):
    """Two passed fixes, the first approved. With `as_github`, a GitHub project."""
    project_id, repo_id, cards = setup(client, fake, replies=[GOOD_RUN, GOOD_OTHER])
    validate(client, project_id, [c["id"] for c in cards])
    v = latest(client, project_id)["validation"]
    approved = client.post(
        f"/api/projects/{project_id}/validations/{v['id']}/approve",
        json={"fix_ids": [cards[0]["id"]]},
    )
    assert approved.status_code == 200, approved.text
    if as_github is not None:
        as_github(project_id)
    return project_id, repo_id, cards


class GitHubCalls:
    """Stand-ins for the client calls delivery makes, counting each one."""

    def __init__(self, monkeypatch, exists=False, fail=None):
        self.calls: list[tuple] = []
        self.exists, self.fail = exists, fail
        monkeypatch.setattr(github, "ensure_repository", granted)
        monkeypatch.setattr(github, "branch_exists", self.branch_exists)
        monkeypatch.setattr(github, "file_at", self.file_at)
        monkeypatch.setattr(github, "create_fix_pull_request", self.create)
        monkeypatch.setattr(github, "branch_head", self.branch_head)

    def names(self) -> list[str]:
        return [c[0] for c in self.calls]

    def branch_exists(self, inst, repo, name):
        self.calls.append(("branch_exists", name))
        return self.exists

    def branch_head(self, inst, repo, branch):
        self.calls.append(("branch_head", branch))
        return "v9"  # the branch moved on after the scan

    def file_at(self, inst, repo, path, ref):
        self.calls.append(("file_at", path, ref))
        return TWO.decode()

    def create(self, inst, repo, sha, base, branch, title, body, files, message):
        self.calls.append(("create", sha, base, branch, title, files))
        if self.fail is not None:
            raise self.fail
        return github.CreatedPull(47, "https://github.com/acme/payments/pull/47")


def deliver_pr(client, project_id, branch="codeaudit/fix", title="Fix"):
    return client.post(
        f"/api/projects/{project_id}/deliveries",
        json={"type": "PULL_REQUEST", "branch_name": branch, "pr_title": title},
    )


def fix_state(db, fix_id) -> tuple[bool, int | None]:
    db.expire_all()
    s = db.get(FixSuggestion, fix_id)
    return bool(s.approved), s.delivery_id


def test_existing_branch_is_refused_before_any_write(
    user_client, fake, inline, fix_inline, validate_inline, as_github, monkeypatch, db
):
    project_id, _, cards = approve_first(user_client, fake, as_github)
    gh = GitHubCalls(monkeypatch, exists=True)
    response = deliver_pr(user_client, project_id)
    assert response.status_code == 409
    assert response.json()["detail"]["message"] == "Branch already exists."
    assert response.json()["detail"]["fields"] == {"branch_name": "Branch already exists."}
    assert gh.names() == ["branch_exists"]  # no file read, no write
    assert fix_state(db, cards[0]["id"]) == (True, None)
    assert db.scalar(select(Delivery)) is None


@pytest.mark.parametrize(
    ("branch", "title", "field"),
    [
        ("a..b", "Fix", "branch_name"),
        ("/x", "Fix", "branch_name"),
        ("x.lock", "Fix", "branch_name"),
        ("", "Fix", "branch_name"),
        ("codeaudit/fix", "", "pr_title"),
        ("codeaudit/fix", "t" * 256, "pr_title"),
    ],
)
def test_branch_name_and_title_are_validated(
    user_client,
    fake,
    inline,
    fix_inline,
    validate_inline,
    as_github,
    monkeypatch,
    db,
    branch,
    title,
    field,
):
    project_id, _, _ = approve_first(user_client, fake, as_github)
    gh = GitHubCalls(monkeypatch)
    response = deliver_pr(user_client, project_id, branch, title)
    assert response.status_code == 422, response.text
    assert field in response.json()["detail"]["fields"]
    assert gh.calls == []
    assert db.scalar(select(Delivery)) is None


def test_pr_branch_starts_at_the_scanned_commit_even_if_the_branch_moved(
    user_client, fake, inline, fix_inline, validate_inline, as_github, monkeypatch, db
):
    project_id, _, _ = approve_first(user_client, fake, as_github)
    scanned = db.scalar(select(Scan)).head_revision
    gh = GitHubCalls(monkeypatch)  # main's head is now "v9"
    assert deliver_pr(user_client, project_id).status_code == 201
    [create] = [c for c in gh.calls if c[0] == "create"]
    assert create[1] == scanned == "v1"
    assert {c[2] for c in gh.calls if c[0] == "file_at"} == {scanned}
    assert "branch_head" not in gh.names()


def test_pr_targets_the_project_branch(
    user_client, fake, inline, fix_inline, validate_inline, as_github, monkeypatch, db
):
    project_id, _, _ = approve_first(user_client, fake, as_github)
    db.get(Project, project_id).branch = "develop"
    db.commit()
    gh = GitHubCalls(monkeypatch)
    assert deliver_pr(user_client, project_id).status_code == 201
    [create] = [c for c in gh.calls if c[0] == "create"]
    assert create[2] == "develop"
    assert list(create[5]) == ["app/a.py"]


def test_pr_number_and_url_are_returned_and_saved(
    user_client, fake, inline, fix_inline, validate_inline, as_github, monkeypatch, db
):
    project_id, _, cards = approve_first(user_client, fake, as_github)
    GitHubCalls(monkeypatch)
    response = deliver_pr(user_client, project_id)
    assert response.status_code == 201, response.text
    out = response.json()
    row = db.scalar(select(Delivery))
    assert (out["pr_number"], out["pr_url"]) == (row.pr_number, row.pr_url)
    assert (row.pr_number, row.type, row.branch_name) == (47, "PULL_REQUEST", "codeaudit/fix")
    assert out["fix_ids"] == [cards[0]["id"]]
    last = latest(user_client, project_id)["last_delivery"]
    assert (last["pr_number"], last["pr_url"]) == (47, "https://github.com/acme/payments/pull/47")


def test_github_failure_saves_no_delivery(
    user_client, fake, inline, fix_inline, validate_inline, as_github, monkeypatch, db
):
    """E9.16: nothing is saved; a retry that works gives exactly one Delivery."""
    project_id, _, cards = approve_first(user_client, fake, as_github)
    gh = GitHubCalls(
        monkeypatch, fail=github.GitHubError("GitHub could not open the pull request.", 502)
    )
    failed = deliver_pr(user_client, project_id)
    assert failed.status_code == 502
    assert db.scalar(select(Delivery)) is None
    assert fix_state(db, cards[0]["id"]) == (True, None)

    gh.fail = None
    retried = deliver_pr(user_client, project_id)
    assert retried.status_code == 201, retried.text
    [row] = db.scalars(select(Delivery)).all()
    assert fix_state(db, cards[0]["id"]) == (True, row.id)


def test_auth_failure_during_delivery_marks_the_connection_invalid(
    user_client, fake, inline, fix_inline, validate_inline, as_github, monkeypatch, db
):
    project_id, _, cards = approve_first(user_client, fake, as_github)
    GitHubCalls(
        monkeypatch,
        fail=github.GitHubError(
            "GitHub refused access while trying to open the pull request.", 401, auth_failed=True
        ),
    )
    response = deliver_pr(user_client, project_id)
    assert response.status_code == 502
    db.expire_all()
    assert db.scalar(select(GitHubConnection)).status == "INVALID"
    assert fix_state(db, cards[0]["id"]) == (True, None)
    assert db.scalar(select(Delivery)) is None


def test_patch_holds_only_the_approved_fixes(
    user_client, fake, inline, fix_inline, validate_inline, db, tmp_path
):
    project_id, _, _ = approve_first(user_client, fake)
    created = user_client.post(f"/api/projects/{project_id}/deliveries", json={"type": "PATCH"})
    assert created.status_code == 201, created.text
    patch = user_client.get(f"/api/projects/{project_id}/deliveries/{created.json()['id']}/patch")
    assert "+    return int(x)" in patch.text
    assert "int(y)" not in patch.text and "-    return eval(y)" not in patch.text
    (tmp_path / "app").mkdir()
    (tmp_path / "app/a.py").write_bytes(TWO)
    (tmp_path / "fix.patch").write_text(patch.text)
    subprocess.run(["git", "apply", "fix.patch"], cwd=tmp_path, check=True)
    result = (tmp_path / "app/a.py").read_text()
    assert "int(x)" in result and "eval(y)" in result


def _stored_archive(db, repo_id: int, tmp_path, name: str) -> tuple[str, dict]:
    db.expire_all()
    repo = db.get(LocalRepository, repo_id)
    row = {c.name: getattr(repo, c.name) for c in LocalRepository.__table__.columns}
    session = new_unit_of_work()
    try:
        dest = tmp_path / name
        get_store(session).get_to(repo.archive_path, dest)
    finally:
        session.close()
    return hashlib.sha256(dest.read_bytes()).hexdigest(), row


def test_patch_leaves_the_upload_and_stored_archive_unchanged(
    user_client, fake, inline, fix_inline, validate_inline, db, tmp_path
):
    project_id, repo_id, _ = approve_first(user_client, fake)
    before = _stored_archive(db, repo_id, tmp_path, "before.zip")
    created = user_client.post(f"/api/projects/{project_id}/deliveries", json={"type": "PATCH"})
    assert created.status_code == 201, created.text
    assert _stored_archive(db, repo_id, tmp_path, "after.zip") == before


def test_patch_is_refused_after_a_newer_version(
    user_client, fake, inline, fix_inline, validate_inline, db
):
    """FR9.18: the patch is against the scanned version; the stored archive is always the
    latest, so a newer upload must stop it."""
    project_id, repo_id, cards = approve_first(user_client, fake)
    new_version(user_client, repo_id, {"app/a.py": TWO + b"\nx = 1\n"})
    response = user_client.post(f"/api/projects/{project_id}/deliveries", json={"type": "PATCH"})
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "scan_outdated"
    assert db.scalar(select(Delivery)) is None
    assert fix_state(db, cards[0]["id"]) == (True, None)


def test_patch_type_rules(
    user_client, fake, inline, fix_inline, validate_inline, as_github, monkeypatch, db
):
    local_id, _, _ = approve_first(user_client, fake)
    pr = deliver_pr(user_client, local_id)
    assert pr.status_code == 422
    assert pr.json()["detail"]["message"] == "Only GitHub projects create Pull Requests."

    as_github(local_id)
    gh = GitHubCalls(monkeypatch)
    patch = user_client.post(f"/api/projects/{local_id}/deliveries", json={"type": "PATCH"})
    assert patch.status_code == 422
    assert patch.json()["detail"]["message"] == "Only local projects download patches."
    assert gh.calls == [] and db.scalar(select(Delivery)) is None
