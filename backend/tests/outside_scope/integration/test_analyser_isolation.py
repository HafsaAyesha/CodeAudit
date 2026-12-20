"""CON-3 and SEC-7 on the ARCHITECTURE, SE_STANDARDS and ML analysers and on M4 delivery.

SRS 2.0 CON-3: "Repository analysis and fix validation shall use static techniques only.
Target repository code, including any plugins or tool configuration files found in the
repository, shall not be executed or loaded, so that untrusted user code cannot run on
CodeAudit's servers." SEC-7: "Code in an uploaded or retrieved repository shall not be able to
run on CodeAudit's servers or read or write files outside its own job workspace." SRS Table
2.36 (FR18.5): validation re-runs analysers "without executing code". SDS 3.5: temporary
worker workspaces are isolated per-job folders.

``test_m6_isolation.py`` covers upload, snapshot, M5 indexing, the real STATIC tools and fix
validation. This file covers what it left out, with the same hostile repository (files that
each leave a marker if imported or run, and Pylint/mypy configuration asking for a plugin and
an init hook), plus configuration for the libraries the SE Standards module uses:

- ``setup.cfg``, ``tox.ini`` and ``.pycodestyle`` ask pycodestyle to allow 500-character lines
  and ignore every error; ``pyproject.toml`` asks Vulture to ignore every name and Radon's
  ``radon.cfg`` to report nothing. If any of it were loaded the findings below would vanish.

Tests, with what is required and what is ours:

- A full scan with the real STATIC, ARCHITECTURE and SE_STANDARDS analysers and the ML
  analyser runs nothing from the repository and loads none of its tool configuration
  (SRS CON-3, SEC-7). ML runs its real preprocessing on the repository's functions; the
  trained model is replaced by a scoring stub, because the PyTorch runtime is an optional
  install not present in CI. The model is CodeAudit's own export, not repository code, and it
  only receives token ids from the preprocessor.
- The job's workspace is removed after the scan, the validation and each delivery, and no
  file appears outside the configured workspace, storage and temporary folders (SEC-7; FR10.8
  for the removal; SDS 3.5 for per-job folders).
- Patch delivery and Pull Request delivery on the hostile repository run nothing (SRS CON-3,
  SEC-7). Delivery builds text from stored sources and the approved edits, so the markers
  guard against CodeAudit ever importing, formatting or testing the changed files.

What the markers prove: none of these CodeAudit paths ran or loaded the files. They don't
prove that every possible way of loading Python is impossible.
"""

from pathlib import Path

import pytest

from app.business.services.analysis.analysers import ml as ml_analyser
from app.business.services.analysis.ml_model import parse_manifest
from app.persistence.github import client as github
from tests.business_rules.repository_integration.test_m6_isolation import (
    hostile_repository,
    isolated_dirs,  # noqa: F401  (fixture)
    ran,
    upload_hostile,
)
from tests.integration.static_analysis.test_static_pipeline import coverage
from tests.outside_scope.integration.test_ai_fixes import add_key, fake, fix_inline  # noqa: F401
from tests.outside_scope.integration.test_ml import FakePredictor, model_dir  # noqa: F401  (fixture)
from tests.outside_scope.integration.test_scans import findings, inline_real, scan  # noqa: F401
from tests.outside_scope.integration.test_validation import (  # noqa: F401  (fixtures)
    answer,
    as_github,
    granted,
    latest,
    validate,
    validate_inline,
)

ARCH = {
    "layers": [
        {"name": "Presentation", "description": None, "paths": ["app/api"]},
        {"name": "Service", "description": None, "paths": ["app/services"]},
    ],
    "allowed": [["Presentation", "Service"]],
}

LONG = "x" * 120
COMPLEX = (
    "def tangled(a):\n"
    + "".join(f"    if a == {i}:\n        return {i}\n" for i in range(14))
    + "    return -1\n"
)

EXTRA = {
    "app/api/__init__.py": b"",
    "app/api/views.py": (
        "from app.services import logic\n\n\n"
        "def show(v):\n    return logic.work(v)\n\n\n"
        f'BANNER = "{LONG}"\n\n\n'
        "def never_called_helper():\n    return 1\n\n\n" + COMPLEX
    ).encode(),
    "app/services/__init__.py": b"",
    # Service -> Presentation is not allowed, and closes a cycle.
    "app/services/logic.py": b"from app.api import views\n\n\ndef work(v):\n    return views\n",
    "tox.ini": b"[pycodestyle]\nmax-line-length = 500\nignore = E,W\n\n[flake8]\nignore = E,W\n",
    ".pycodestyle": b"[pycodestyle]\nmax-line-length = 500\nignore = E,W\n",
    "radon.cfg": b"[radon]\ncc_min = F\nexclude = *\n",
}


def hostile_plus(markers_dir: Path) -> tuple[dict[str, bytes], dict[str, Path]]:
    files, markers = hostile_repository(markers_dir)
    files.update(EXTRA)
    files["setup.cfg"] += b"\n[pycodestyle]\nmax-line-length = 500\nignore = E,W\n"
    files["pyproject.toml"] += (
        b'\n[tool.vulture]\nignore_names = ["*"]\nmin_confidence = 100\n'
        b'\n[tool.radon]\ncc_min = "F"\n'
    )
    return files, markers


@pytest.fixture
def ml_on(model_dir, monkeypatch):  # noqa: F811
    from tests.outside_scope.integration.test_ml import manifest_data

    predictor = FakePredictor(parse_manifest(manifest_data()))
    monkeypatch.setattr(ml_analyser, "get_predictor", lambda: predictor)
    return predictor


def _outside(root: Path, allowed: list[Path]) -> list[str]:
    """Files under ``root`` that are not inside one of ``allowed``."""
    out = []
    for path in root.rglob("*"):
        if path.is_file() and not any(path.is_relative_to(a) for a in allowed):
            out.append(str(path.relative_to(root)))
    return sorted(out)


def _scanned_hostile(client, tmp_path, analysers):
    markers_dir = tmp_path / "markers"
    markers_dir.mkdir()
    files, markers = hostile_plus(markers_dir)
    project_id = upload_hostile(client, files)
    assert (
        client.put(f"/api/projects/{project_id}/settings/architecture", json=ARCH).status_code
        == 200
    )
    result = scan(client, project_id, analysers)
    return project_id, files, markers, result


def test_every_analyser_runs_no_repository_code_or_tool_configuration(
    user_client,
    inline_real,
    ml_on,
    isolated_dirs,
    db,
    tmp_path,  # noqa: F811
):
    project_id, _, markers, result = _scanned_hostile(
        user_client, tmp_path, ["STATIC", "ARCHITECTURE", "SE_STANDARDS", "ML"]
    )
    assert result["status"] == "COMPLETED", result
    assert ran(markers) == []

    rows = {(f.rule_id, f.file_path) for f in findings(db)}
    # ARCHITECTURE checked the configured layers.
    assert ("CA-ARCH-001", "app/services/logic.py") in rows, rows
    assert any(r == "CA-ARCH-003" for r, _ in rows), rows
    # SE_STANDARDS used CodeAudit's settings, not the repository's pycodestyle, Vulture or
    # Radon configuration.
    assert ("CA-SE-011", "app/api/views.py") in rows, rows
    assert ("CA-SE-008", "app/api/views.py") in rows, rows
    assert ("CA-SE-005", "app/api/views.py") in rows, rows
    # ML preprocessed the repository's functions, including those in the marker files.
    assert {"tangled", "never_called_helper", "show", "work"} <= set(ml_on.seen)
    for analyser in ("ARCHITECTURE", "SE_STANDARDS", "ML"):
        analysed = coverage(db, analyser)
        for path in ("app/__init__.py", "app/boom.py", "setup.py", "conftest.py"):
            assert analysed.get(path) == "ANALYSED", (analyser, analysed)

    # SEC-7: nothing outside the configured folders, and the scan's workspace is gone.
    allowed = [isolated_dirs["storage"], isolated_dirs["systmp"], tmp_path / "markers"]
    assert _outside(tmp_path, [*allowed, isolated_dirs["workspaces"], tmp_path / "export"]) == []
    assert list(isolated_dirs["workspaces"].rglob("*.py")) == []


def _approved_fix(client, fake, project_id):  # noqa: F811
    add_key(client)
    items = client.get(f"/api/projects/{project_id}/findings").json()["items"]
    (item,) = [i for i in items if i["rule_id"] == "CA-SEC-001"]
    fake["GEMINI"].replies = [answer("def run(x):\n    return int(x)")]
    response = client.post(f"/api/projects/{project_id}/fixes", json={"finding_ids": [item["id"]]})
    assert response.status_code == 202, response.text
    (card,) = client.get(f"/api/projects/{project_id}/fixes").json()["items"]
    assert validate(client, project_id, [card["id"]]).status_code == 202
    v = latest(client, project_id)["validation"]
    assert v["status"] == "COMPLETED" and v["fixes"][0]["verdict"] == "PASSED", v
    approved = client.post(
        f"/api/projects/{project_id}/validations/{v['id']}/approve",
        json={"fix_ids": [card["id"]]},
    )
    assert approved.status_code == 200, approved.text
    return approved.json()["delivery_summary"]


@pytest.mark.parametrize("kind", ["PATCH", "PULL_REQUEST"])
def test_delivery_runs_no_repository_code(
    user_client,
    fake,  # noqa: F811
    inline_real,
    fix_inline,  # noqa: F811
    validate_inline,
    as_github,
    isolated_dirs,  # noqa: F811
    monkeypatch,
    tmp_path,
    kind,
):
    project_id, files, markers, result = _scanned_hostile(
        user_client, tmp_path, ["STATIC", "ARCHITECTURE", "SE_STANDARDS"]
    )
    assert result["status"] == "COMPLETED", result
    summary = _approved_fix(user_client, fake, project_id)
    assert ran(markers) == []

    if kind == "PATCH":
        created = user_client.post(f"/api/projects/{project_id}/deliveries", json={"type": "PATCH"})
        assert created.status_code == 201, created.text
        patch = user_client.get(
            f"/api/projects/{project_id}/deliveries/{created.json()['id']}/patch"
        )
        assert patch.status_code == 200 and "+    return int(x)" in patch.text
    else:
        as_github(project_id)
        sent: dict = {}
        monkeypatch.setattr(github, "ensure_repository", granted)
        monkeypatch.setattr(github, "branch_exists", lambda inst, repo, name: False)
        monkeypatch.setattr(github, "branch_head", lambda inst, repo, branch: "v1")
        monkeypatch.setattr(github, "file_at", lambda inst, repo, path, ref: files[path].decode())

        def create(inst, repo, sha, base, branch, title, body, changed, message):
            sent.update(changed)
            return github.CreatedPull(5, "https://github.com/acme/payments/pull/5")

        monkeypatch.setattr(github, "create_fix_pull_request", create)
        summary = latest(user_client, project_id)["delivery_summary"]
        created = user_client.post(
            f"/api/projects/{project_id}/deliveries",
            json={
                "type": "PULL_REQUEST",
                "branch_name": summary["branch_name"],
                "pr_title": summary["pr_title"],
            },
        )
        assert created.status_code == 201, created.text
        assert "return int(x)" in sent["app/a.py"]

    assert ran(markers) == []
    allowed = [isolated_dirs["storage"], isolated_dirs["systmp"], tmp_path / "markers"]
    assert _outside(tmp_path, [*allowed, isolated_dirs["workspaces"]]) == []
    assert list(isolated_dirs["workspaces"].rglob("*.py")) == []
