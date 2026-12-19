import httpx
import pytest
from sqlalchemy import func, select

from app.business.rules.catalogue import DEFAULT_EXCLUSIONS, DEFAULT_THRESHOLDS, RULES
from app.persistence.database.models import (
    ArchitectureLayer,
    LayerDependency,
    Project,
    ProjectConfiguration,
)
from app.persistence.github import client as github
from tests.conftest import login, register
from tests.functional.repository_integration.test_github import REPOS as REPOS_FOR_PROJECTS
from tests.functional.repository_integration.test_github import FakeGitHub, connect
from tests.functional.repository_integration.test_github import gh as gh  # noqa: F401  (fixture)
from tests.functional.repository_integration.test_local_repositories import zip_bytes
from tests.outside_scope.integration.test_scans import analysers, inline  # noqa: F401  (fixtures)


def make_local_repo(client, name="legacy-billing") -> int:
    data = zip_bytes(
        {"app/api/routes.py": b"x=1\n", "app/services/billing.py": b"y=2\n", "tests/test_a.py": b""}
    )
    response = client.post(
        "/api/local-repositories",
        data={"name": name},
        files={"file": ("r.zip", data, "application/zip")},
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


def create_local_project(client, name="inventory-api", repo_name="legacy-billing"):
    repo_id = make_local_repo(client, repo_name)
    return client.post(
        "/api/projects",
        json={"name": name, "source_type": "LOCAL", "local_repository_id": repo_id},
    )


class TreeGitHub(FakeGitHub):
    def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/repos/acme-labs/payments-service":
            return httpx.Response(
                200,
                json={
                    "id": 11,
                    "full_name": "acme-labs/payments-service",
                    "name": "payments-service",
                    "private": True,
                    "default_branch": "main",
                },
            )
        if path == "/repos/acme-labs/payments-service/git/trees/main":
            return httpx.Response(
                200,
                json={
                    "tree": [
                        {"path": "app", "type": "tree"},
                        {"path": "app/api", "type": "tree"},
                        {"path": "app/api/x.py", "type": "blob"},
                    ]
                },
            )
        return super().__call__(request)


@pytest.fixture
def gh_tree(gh):  # noqa: F811
    fake = TreeGitHub()
    github.set_transport(httpx.MockTransport(fake))
    return fake


# ------------------------------------------------------------------ creation


def test_create_local_project_applies_defaults(user_client, db):
    response = create_local_project(user_client)
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["source_type"] == "LOCAL"
    assert body["local_repository_name"] == "legacy-billing"
    assert body["local_version"] == 1
    config = db.scalar(select(ProjectConfiguration))
    assert config.enabled_analysers == ["STATIC", "ML", "ARCHITECTURE", "SE_STANDARDS"]
    assert config.thresholds == DEFAULT_THRESHOLDS
    assert config.exclusions == DEFAULT_EXCLUSIONS
    assert config.pr_comments_enabled is False
    assert db.scalar(select(func.count()).select_from(ArchitectureLayer)) == 0


def test_local_repository_links_to_only_one_project(user_client):
    repo_id = make_local_repo(user_client)
    body = {"source_type": "LOCAL", "local_repository_id": repo_id}
    assert user_client.post("/api/projects", json={"name": "a", **body}).status_code == 201
    second = user_client.post("/api/projects", json={"name": "b", **body})
    assert second.status_code == 409
    listing = user_client.get("/api/local-repositories").json()
    assert listing[0]["linked_project"] == "a"


def test_linked_local_repository_cannot_be_deleted(user_client):
    create_local_project(user_client)
    repo_id = user_client.get("/api/local-repositories").json()[0]["id"]
    response = user_client.delete(f"/api/local-repositories/{repo_id}")
    assert response.status_code == 409
    assert response.json()["detail"]["message"] == "Delete the linked project first."


def test_project_names_are_unique_and_required(user_client):
    assert create_local_project(user_client).status_code == 201
    dup = create_local_project(user_client, repo_name="other")
    assert dup.status_code == 409
    assert dup.json()["detail"]["fields"]["name"] == "You already have a project with this name."
    empty = user_client.post(
        "/api/projects", json={"name": " ", "source_type": "LOCAL", "local_repository_id": 1}
    )
    assert empty.status_code == 422


def test_github_project_requires_connection(user_client):
    response = user_client.post(
        "/api/projects",
        json={
            "name": "p",
            "source_type": "GITHUB",
            "github_repo_full_name": "acme-labs/payments-service",
            "branch": "main",
        },
    )
    assert response.status_code == 409
    assert response.json()["detail"]["message"] == "Connect GitHub first."


def test_create_github_project(user_client, gh_tree):
    connect(user_client)
    body = {
        "name": "payments-service",
        "source_type": "GITHUB",
        "github_repo_full_name": "acme-labs/payments-service",
        "branch": "main",
    }
    bad_branch = user_client.post("/api/projects", json={**body, "branch": "nope"})
    assert bad_branch.status_code == 422
    response = user_client.post("/api/projects", json=body)
    assert response.status_code == 201, response.text
    assert response.json()["branch"] == "main"
    project_id = response.json()["id"]
    assert user_client.get(f"/api/projects/{project_id}/folders").json() == {
        "folders": ["app", "app/api"]
    }


def test_edit_name_and_branch_but_not_source(user_client, gh_tree):
    connect(user_client)
    project_id = user_client.post(
        "/api/projects",
        json={
            "name": "payments-service",
            "source_type": "GITHUB",
            "github_repo_full_name": "acme-labs/payments-service",
            "branch": "main",
        },
    ).json()["id"]
    response = user_client.put(
        f"/api/projects/{project_id}",
        json={"name": "payments", "branch": "feature/x", "source_type": "LOCAL"},
    )
    assert response.status_code == 200
    assert response.json()["name"] == "payments"
    assert response.json()["branch"] == "feature/x"
    assert response.json()["source_type"] == "GITHUB"


def test_projects_are_private_to_their_owner(user_client, client):
    project_id = create_local_project(user_client).json()["id"]
    other = client.__class__(client.app)
    register(other, email="other@example.com")
    login(other, email="other@example.com")
    assert other.get("/api/projects").json() == []
    for method, url in [
        ("get", f"/api/projects/{project_id}"),
        ("get", f"/api/projects/{project_id}/settings"),
        ("delete", f"/api/projects/{project_id}"),
    ]:
        assert getattr(other, method)(url).status_code == 404


def test_delete_project_removes_configuration(user_client, db):
    project_id = create_local_project(user_client).json()["id"]
    assert user_client.delete(f"/api/projects/{project_id}").status_code == 204
    assert db.scalar(select(func.count()).select_from(Project)) == 0
    assert db.scalar(select(func.count()).select_from(ProjectConfiguration)) == 0
    # The local repository is unlinked and can now be deleted.
    repo_id = user_client.get("/api/local-repositories").json()[0]["id"]
    assert user_client.delete(f"/api/local-repositories/{repo_id}").status_code == 204


def test_account_deletion_with_projects_and_linked_repos(user_client, db):
    create_local_project(user_client)
    assert user_client.post("/api/me/delete", json={"password": "Secret123"}).status_code == 204
    assert db.scalar(select(func.count()).select_from(Project)) == 0


def test_local_folder_picker(user_client):
    project_id = create_local_project(user_client).json()["id"]
    assert user_client.get(f"/api/projects/{project_id}/folders").json() == {
        "folders": ["app", "app/api", "app/services", "tests"]
    }


# ------------------------------------------------------------------ settings


@pytest.fixture
def project_id(user_client) -> int:
    return create_local_project(user_client).json()["id"]


ARCH = {
    "layers": [
        {"name": "Presentation", "description": "HTTP routes", "paths": ["app/api"]},
        {"name": "Service", "description": None, "paths": ["app/services/"]},
    ],
    "allowed": [["Presentation", "Service"]],
}


def test_save_architecture(user_client, project_id, db):
    response = user_client.put(f"/api/projects/{project_id}/settings/architecture", json=ARCH)
    assert response.status_code == 200, response.text
    assert response.json()["message"] == "Saved. Applies from the next scan."
    arch = user_client.get(f"/api/projects/{project_id}/settings").json()["architecture"]
    assert [layer["name"] for layer in arch["layers"]] == ["Presentation", "Service"]
    assert arch["layers"][1]["paths"] == ["app/services"]  # trailing slash normalised
    assert arch["allowed"] == [["Presentation", "Service"]]
    # Saving again replaces everything.
    user_client.put(
        f"/api/projects/{project_id}/settings/architecture", json={"layers": [], "allowed": []}
    )
    assert db.scalar(select(func.count()).select_from(LayerDependency)) == 0


@pytest.mark.parametrize(
    "change, message",
    [
        (
            {"layers": [{"name": "A", "paths": ["a"]}, {"name": "a", "paths": ["b"]}]},
            "Layer name already exists.",
        ),
        ({"layers": [{"name": "A", "paths": []}]}, "Map at least one path to each layer."),
        (
            {"layers": [{"name": "A", "paths": ["x"]}, {"name": "B", "paths": ["x"]}]},
            "x already belongs to A.",
        ),
        (
            {"layers": [{"name": "A", "paths": ["a"]}], "allowed": [["A", "A"]]},
            "Dependency rules must name two different layers.",
        ),
    ],
)
def test_architecture_validation(user_client, project_id, change, message):
    response = user_client.put(
        f"/api/projects/{project_id}/settings/architecture", json={"allowed": [], **change}
    )
    assert response.status_code == 422
    assert response.json()["detail"]["message"] == message


def test_architecture_rejects_parent_paths(user_client, project_id):
    response = user_client.put(
        f"/api/projects/{project_id}/settings/architecture",
        json={"layers": [{"name": "A", "paths": ["../etc"]}], "allowed": []},
    )
    assert response.status_code == 422


def test_rule_settings(user_client, project_id):
    response = user_client.put(
        f"/api/projects/{project_id}/settings/rules",
        json={
            "enabled_analysers": ["SE_STANDARDS", "STATIC"],
            "rule_settings": {
                "CA-SEC-002": {"enabled": True, "severity_override": "CRITICAL"},
                "CA-REL-001": {"enabled": False},
                "CA-SE-001": {"enabled": True},  # default: not stored
            },
        },
    )
    assert response.status_code == 200, response.text
    settings = response.json()["settings"]
    assert settings["enabled_analysers"] == ["STATIC", "SE_STANDARDS"]
    assert settings["rule_settings"] == {
        "CA-SEC-002": {"severity_override": "CRITICAL"},
        "CA-REL-001": {"enabled": False},
    }


def test_at_least_one_analyser(user_client, project_id):
    response = user_client.put(
        f"/api/projects/{project_id}/settings/rules",
        json={"enabled_analysers": [], "rule_settings": {}},
    )
    assert response.status_code == 422
    assert "At least one analyser must be enabled." in str(response.json())


def test_unknown_rule_rejected(user_client, project_id):
    response = user_client.put(
        f"/api/projects/{project_id}/settings/rules",
        json={"enabled_analysers": ["STATIC"], "rule_settings": {"CA-NOPE": {"enabled": False}}},
    )
    assert response.status_code == 422


def test_thresholds(user_client, project_id):
    good = {**DEFAULT_THRESHOLDS, "max_nesting": 4, "docstrings_required": ["METHOD", "MODULE"]}
    response = user_client.put(f"/api/projects/{project_id}/settings/thresholds", json=good)
    assert response.status_code == 200
    assert response.json()["settings"]["thresholds"]["docstrings_required"] == ["MODULE", "METHOD"]
    for bad in (0, -3, "abc", 2.5):
        r = user_client.put(
            f"/api/projects/{project_id}/settings/thresholds",
            json={**DEFAULT_THRESHOLDS, "max_nesting": bad},
        )
        assert r.status_code == 422, bad


def test_exclusions_and_pr_comments(user_client, project_id):
    url = f"/api/projects/{project_id}/settings/exclusions"
    ok = user_client.put(
        url, json={"exclusions": ["venv", "tests/fixtures/**"], "pr_comments_enabled": False}
    )
    assert ok.json()["settings"]["exclusions"] == ["venv", "tests/fixtures/**"]
    assert (
        user_client.put(
            url, json={"exclusions": ["a", "a"], "pr_comments_enabled": False}
        ).status_code
        == 422
    )
    assert (
        user_client.put(url, json={"exclusions": [" "], "pr_comments_enabled": False}).status_code
        == 422
    )
    local_pr = user_client.put(url, json={"exclusions": [], "pr_comments_enabled": True})
    assert local_pr.status_code == 422
    assert local_pr.json()["detail"]["message"] == "Available for GitHub projects only."


def test_rule_catalogue(user_client):
    body = user_client.get("/api/analysis/rules").json()
    counts = {a["id"]: len(a["rules"]) for a in body["analysers"]}
    assert counts == {"STATIC": 24, "ML": 6, "ARCHITECTURE": 3, "SE_STANDARDS": 12}
    assert sum(counts.values()) == len(RULES)


# ------------------------------------------------------------------ Phase 6: repository management


def _versions(client):
    return client.get("/api/local-repositories").json()[0]["versions"]


def test_version_history_lists_the_scans_that_used_each_version(user_client, inline):
    from tests.outside_scope.integration.test_scans import new_version, scan, upload_project

    project_id, repo_id = upload_project(user_client, {"app/a.py": b"x = 1\n"})
    assert _versions(user_client)[0]["scan_numbers"] == []
    scan(user_client, project_id)
    scan(user_client, project_id)
    new_version(user_client, repo_id, {"app/a.py": b"x = 2\n"})
    scan(user_client, project_id)
    by_version = {v["version_number"]: v["scan_numbers"] for v in _versions(user_client)}
    assert by_version == {2: [3], 1: [1, 2]}


def test_github_list_marks_repositories_already_in_a_project(user_client, gh_tree):
    connect(user_client)
    user_client.post(
        "/api/projects",
        json={
            "name": "payments",
            "source_type": "GITHUB",
            "github_repo_full_name": "acme-labs/payments-service",
            "branch": "main",
        },
    )
    repos = user_client.get("/api/github/repositories").json()["repositories"]
    assert {r["full_name"]: r["project"] for r in repos} == {
        "acme-labs/payments-service": "payments",
        "acme-labs/shared-utils": None,
    }


def test_another_users_project_is_not_shown_as_mine(user_client, gh_tree):
    from fastapi.testclient import TestClient

    from app.main import create_app

    connect(user_client)
    client = TestClient(create_app())
    register(client, email="omar@example.com")
    login(client, email="omar@example.com")
    connect(client)  # Omar's GitHub user can reach the same installation
    client.post(
        "/api/projects",
        json={
            "name": "omars-project",
            "source_type": "GITHUB",
            "github_repo_full_name": "acme-labs/payments-service",
            "branch": "main",
        },
    )
    repos = user_client.get("/api/github/repositories").json()["repositories"]
    assert all(r["project"] is None for r in repos)
    assert user_client.get("/api/local-repositories").json() == []


def test_create_project_handoff_revalidates_the_local_repository(user_client):
    from fastapi.testclient import TestClient

    from app.main import create_app

    client = TestClient(create_app())
    register(client, email="omar@example.com")
    login(client, email="omar@example.com")
    other_repo = make_local_repo(client, "omars-repo")
    response = user_client.post(
        "/api/projects",
        json={"name": "p", "source_type": "LOCAL", "local_repository_id": other_repo},
    )
    assert response.status_code in (404, 422)
    assert client.get("/api/local-repositories").json()[0]["linked_project"] is None


# ------------------------------------------- M6 Phase 2B: FR4.8 to FR4.10 through M2


def _create(client, full_name="acme-labs/payments-service", branch="main"):
    return client.post(
        "/api/projects",
        json={
            "name": full_name.split("/")[1],
            "source_type": "GITHUB",
            "github_repo_full_name": full_name,
            "branch": branch,
        },
    )


def test_create_project_offers_only_accessible_repositories(user_client, gh_tree, db):
    """FR4.9: a repository outside the installation's list can't become a project."""
    connect(user_client)
    gh_tree.repos = REPOS_FOR_PROJECTS[:1]  # shared-utils no longer granted
    refused = _create(user_client, "acme-labs/shared-utils", "develop")
    assert refused.status_code == 409
    assert refused.json()["detail"]["code"] == "repository_not_accessible"
    assert db.scalar(select(func.count()).select_from(Project)) == 0
    assert _create(user_client).status_code == 201


@pytest.mark.parametrize("how", ["invalid", "revoked"])
def test_create_project_refused_when_connection_invalid_or_revoked(user_client, gh_tree, db, how):
    """FR4.8: a GitHub project needs a working connection. Today both cases answer
    "Connect GitHub first." (409 github_not_connected), the same as no connection."""
    connect(user_client)
    if how == "invalid":
        gh_tree.installation_status = 404
        assert user_client.get("/api/github/repositories").status_code == 409
        gh_tree.installation_status = 200
    else:
        assert user_client.delete("/api/github/connection").status_code == 204
    response = _create(user_client)
    assert response.status_code == 409
    assert response.json()["detail"]["message"] == "Connect GitHub first."
    assert db.scalar(select(func.count()).select_from(Project)) == 0
