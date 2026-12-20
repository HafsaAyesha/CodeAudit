"""SEC-1 on the project, scan, finding, fix, validation and delivery routes (SRS 2.0, 2.7).

SRS 2.0 SEC-1: "A user shall not be able to view or change another user's projects,
repositories, uploads, scans, findings or API keys. Security testing of every API endpoint
with a second account shall find 0 successful cross-account accesses." SDS 3.5: "Every
user-owned table links back to a user, directly or through its project, so each query is
restricted to the owner's data (SEC-1)."

The M6 routes (GitHub, local repositories, uploads, pull requests, folders) are swept in
``test_m6_cross_account.py``. This file covers the rest: M2 projects and settings, M3 scans,
findings and exports, M4 fixes, validations and deliveries, the provider keys and the
running-jobs check.

Sara owns a scanned local project with two passed fixes, the first approved and delivered as
a patch, and a Gemini key. Omar, a second account, owns his own scanned project with a ready
fix. Each test checks both sides: Omar gets no access, and Sara's data, read back through her
own session, is unchanged afterwards.

Two kinds of attempt:

- Omar uses Sara's project id on every route (expected 404, our policy so ids aren't
  confirmed).
- Omar uses his own project id with Sara's finding, fix, validation or delivery ids. This
  is where a check on the project alone would not be enough: every child lookup must also be
  restricted to the project. Expected 404, or the existing 422 for ids that don't
  belong to his latest scan, as long as nothing of Sara's is read or changed. Requesting
  fixes for Sara's finding ids answers 422 ("not in the latest scan"), exactly as for ids that
  don't exist; every other attempt answers 404.

Route -> test

- GET    /api/projects
    test_omar_lists_only_his_own_projects
- POST   /api/projects (Sara's local_repository_id)
    test_omar_cannot_build_a_project_on_saras_repository
- Every route under /api/projects/{id} with Sara's project id: GET/PUT/DELETE the project;
  GET settings and PUT settings/architecture|rules|thresholds|exclusions; GET scan-options,
  scans, scans/current, scans/{n} and POST scans; GET dashboard, findings, findings/{fid},
  exports and POST findings/status; GET/POST fixes and POST fixes/{sid}/regenerate|reject;
  POST validations, GET validations/latest, POST validations/{vid}/approve; GET
  branch-exists, POST deliveries, GET deliveries/{did}/patch
    test_omar_gets_404_on_every_route_of_saras_project
- The same routes with guessed project ids 1..5
    test_omar_guessed_project_ids_get_no_access
- Omar's own project id with Sara's finding, fix, validation and delivery ids
    test_omar_cannot_reach_saras_items_through_his_own_project
- GET /api/me/llm-providers, PUT /api/me/llm-providers/default, DELETE .../{provider}
    test_omar_cannot_see_or_change_saras_provider_key;
    test_ai_fixes.py::test_keys_are_private_to_each_user
- GET /api/me/running-jobs, POST /api/me/delete
    test_running_jobs_count_only_the_callers_own_work

Not resource routes: /api/auth/* (no user resource before login), /api/me GET/PUT, password,
settings and delete (act on the caller only), /api/analysis/rules (the shared rule catalogue),
/api/health*. PUT /api/me/llm-providers/{provider} only ever writes the caller's own key.
"""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.persistence.database.models import Project
from tests.conftest import PASSWORD, login, register
from tests.outside_scope.integration.test_ai_fixes import (  # noqa: F401  (fixtures)
    add_key,
    fake,
    fix_inline,
)
from tests.outside_scope.integration.test_findings import export
from tests.outside_scope.integration.test_projects import ARCH
from tests.outside_scope.integration.test_scans import (  # noqa: F401  (fixtures)
    analysers,
    inline,
    scan,
    upload_project,
)
from tests.outside_scope.integration.test_validation import (  # noqa: F401  (fixtures)
    approve_first,
    validate_inline,
)

THRESHOLDS = {
    "max_function_lines": 10,
    "max_class_lines": 100,
    "max_module_lines": 200,
    "max_nesting": 2,
    "max_complexity": 3,
    "min_duplicate_lines": 4,
    "docstrings_required": ["MODULE"],
}


def _state(client: TestClient, project_id: int, delivery_id: int) -> dict:
    """Everything Sara can read about her own data, through her own session."""
    base = f"/api/projects/{project_id}"
    paths = {
        "projects": "/api/projects",
        "project": base,
        "settings": f"{base}/settings",
        "scans": f"{base}/scans",
        "scan": f"{base}/scans/1",
        "dashboard": f"{base}/dashboard",
        "findings": f"{base}/findings",
        "fixes": f"{base}/fixes",
        "latest": f"{base}/validations/latest",
        "providers": "/api/me/llm-providers",
        "local": "/api/local-repositories",
    }
    out = {}
    for name, path in paths.items():
        response = client.get(path)
        assert response.status_code == 200, (path, response.text)
        out[name] = response.json()
    patch = client.get(f"{base}/deliveries/{delivery_id}/patch")
    assert patch.status_code == 200
    out["patch"] = patch.text
    exported = export(client, project_id, "findings", "json").json()
    exported.pop("generated_at")  # the time of the export itself
    out["export"] = exported
    return out


@pytest.fixture
def sara(client, fake, inline, fix_inline, validate_inline):  # noqa: F811
    assert register(client).status_code == 201
    assert login(client).status_code == 200
    project_id, repo_id, cards = approve_first(client, fake)
    created = client.post(f"/api/projects/{project_id}/deliveries", json={"type": "PATCH"})
    assert created.status_code == 201, created.text
    findings = client.get(f"/api/projects/{project_id}/findings").json()["items"]
    validation = client.get(f"/api/projects/{project_id}/validations/latest").json()
    ids = {
        "project": project_id,
        "repo": repo_id,
        "fixes": [c["id"] for c in cards],
        "findings": [f["id"] for f in findings],
        "validation": validation["validation"]["id"],
        "delivery": created.json()["id"],
    }
    ids["before"] = _state(client, project_id, ids["delivery"])
    return client, ids


@pytest.fixture
def omar(client, fake):  # noqa: F811
    other = TestClient(client.app)
    assert register(other, "omar@example.com").status_code == 201
    assert login(other, "omar@example.com").status_code == 200
    return other


def _unchanged(sara) -> None:
    client, ids = sara
    assert _state(client, ids["project"], ids["delivery"]) == ids["before"]


def _project_routes(project_id: int, ids: dict) -> list[tuple[str, str, dict]]:
    base = f"/api/projects/{project_id}"
    fid, sid = ids["findings"][0], ids["fixes"][1]
    return [
        ("get", base, {}),
        ("put", base, {"json": {"name": "taken-over"}}),
        ("get", f"{base}/settings", {}),
        ("put", f"{base}/settings/architecture", {"json": ARCH}),
        (
            "put",
            f"{base}/settings/rules",
            {"json": {"enabled_analysers": ["STATIC"], "rule_settings": {}}},
        ),
        ("put", f"{base}/settings/thresholds", {"json": THRESHOLDS}),
        (
            "put",
            f"{base}/settings/exclusions",
            {"json": {"exclusions": ["app/"], "pr_comments_enabled": False}},
        ),
        ("get", f"{base}/scan-options", {}),
        ("post", f"{base}/scans", {"json": {"analysers": ["STATIC"]}}),
        ("get", f"{base}/scans", {}),
        ("get", f"{base}/scans/current", {}),
        ("get", f"{base}/scans/1", {}),
        ("get", f"{base}/dashboard", {}),
        ("get", f"{base}/findings", {}),
        ("get", f"{base}/findings/{fid}", {}),
        (
            "post",
            f"{base}/findings/status",
            {"json": {"finding_ids": [fid], "status": "IGNORED"}},
        ),
        ("get", f"{base}/exports", {"params": {"content": "findings", "format": "csv"}}),
        ("get", f"{base}/exports", {"params": {"content": "summary", "format": "json"}}),
        ("get", f"{base}/fixes", {}),
        ("post", f"{base}/fixes", {"json": {"finding_ids": [fid]}}),
        ("post", f"{base}/fixes/{sid}/regenerate", {}),
        ("post", f"{base}/fixes/{sid}/reject", {}),
        ("post", f"{base}/validations", {"json": {"fix_ids": [sid]}}),
        ("get", f"{base}/validations/latest", {}),
        (
            "post",
            f"{base}/validations/{ids['validation']}/approve",
            {"json": {"fix_ids": [sid]}},
        ),
        ("get", f"{base}/branch-exists", {"params": {"name": "codeaudit/fix"}}),
        ("post", f"{base}/deliveries", {"json": {"type": "PATCH"}}),
        ("get", f"{base}/deliveries/{ids['delivery']}/patch", {}),
        ("delete", base, {}),
    ]


def test_omar_gets_404_on_every_route_of_saras_project(sara, omar):
    _, ids = sara
    for method, url, kwargs in _project_routes(ids["project"], ids):
        response = getattr(omar, method)(url, **kwargs)
        assert response.status_code == 404, (method, url, response.status_code, response.text)
        assert "inventory-api" not in response.text
    _unchanged(sara)


def test_omar_guessed_project_ids_get_no_access(sara, omar):
    _, ids = sara
    for guess in range(1, 6):
        for method, url, kwargs in _project_routes(guess, ids):
            response = getattr(omar, method)(url, **kwargs)
            assert response.status_code == 404, (method, url, response.status_code)
    _unchanged(sara)


def test_omar_lists_only_his_own_projects(sara, omar):
    assert omar.get("/api/projects").json() == []
    _unchanged(sara)


def test_omar_cannot_build_a_project_on_saras_repository(sara, omar, db):
    _, ids = sara
    response = omar.post(
        "/api/projects",
        json={"name": "borrowed", "source_type": "LOCAL", "local_repository_id": ids["repo"]},
    )
    assert response.status_code in (404, 422), response.text
    assert db.scalar(select(func.count()).select_from(Project)) == 1
    _unchanged(sara)


@pytest.fixture
def omars_project(omar, fake):  # noqa: F811
    """Omar's own scanned project with one ready fix, so his project checks pass."""
    add_key(omar)
    project_id, _ = upload_project(omar, {"app/mine.py": b"def go(v):\n    return eval(v)\n"})
    scan(omar, project_id)
    finding = omar.get(f"/api/projects/{project_id}/findings").json()["items"][0]
    response = omar.post(f"/api/projects/{project_id}/fixes", json={"finding_ids": [finding["id"]]})
    assert response.status_code == 202, response.text
    return project_id


def test_omar_cannot_reach_saras_items_through_his_own_project(sara, omar, omars_project):
    _, ids = sara
    base = f"/api/projects/{omars_project}"
    fid = ids["findings"][0]
    attempts = [
        ("get", f"{base}/findings/{fid}", {}, (404,)),
        (
            "post",
            f"{base}/findings/status",
            {"json": {"finding_ids": ids["findings"], "status": "IGNORED"}},
            (404,),
        ),
        ("post", f"{base}/fixes", {"json": {"finding_ids": ids["findings"]}}, (422,)),
        ("post", f"{base}/fixes/{ids['fixes'][1]}/regenerate", {}, (404,)),
        ("post", f"{base}/fixes/{ids['fixes'][1]}/reject", {}, (404,)),
        ("post", f"{base}/validations", {"json": {"fix_ids": ids["fixes"]}}, (404,)),
        (
            "post",
            f"{base}/validations/{ids['validation']}/approve",
            {"json": {"fix_ids": ids["fixes"]}},
            (404,),
        ),
        ("get", f"{base}/deliveries/{ids['delivery']}/patch", {}, (404,)),
    ]
    for method, url, kwargs, allowed in attempts:
        response = getattr(omar, method)(url, **kwargs)
        assert response.status_code in allowed, (method, url, response.status_code, response.text)
        assert "eval(x)" not in response.text and "int(x)" not in response.text
    # Omar's own listing never shows Sara's fixes or findings.
    cards = omar.get(f"{base}/fixes").json()["items"]
    assert {c["id"] for c in cards}.isdisjoint(ids["fixes"])
    found = omar.get(f"{base}/findings").json()["items"]
    assert {f["id"] for f in found}.isdisjoint(ids["findings"])
    _unchanged(sara)


def test_omar_cannot_see_or_change_saras_provider_key(sara, omar):
    body = omar.get("/api/me/llm-providers").json()
    assert all(p["status"] == "NOT_CONFIGURED" for p in body["providers"])
    assert body["default_provider"] is None
    assert omar.delete("/api/me/llm-providers/GEMINI").status_code == 404
    default = omar.put("/api/me/llm-providers/default", json={"provider": "GEMINI"})
    assert default.status_code == 422
    _unchanged(sara)


def test_running_jobs_count_only_the_callers_own_work(sara, omar, monkeypatch):
    client, ids = sara
    from app.business.services.scans import scans as scan_service

    monkeypatch.setattr(scan_service, "_enqueue", lambda scan_id: None)
    started = client.post(f"/api/projects/{ids['project']}/scans", json={"analysers": ["STATIC"]})
    assert started.status_code == 201, started.text
    assert client.get("/api/me/running-jobs").json()["running"] is True
    assert omar.get("/api/me/running-jobs").json()["running"] is False
    # Omar can't delete his account into Sara's data either: it only removes his own.
    assert omar.post("/api/me/delete", json={"password": PASSWORD}).status_code == 204
    assert client.get(f"/api/projects/{ids['project']}").status_code == 200
