"""M6 Phase 1C: no repository code runs (CON-3), and no read or write outside the job's
workspace (SEC-7). SRS 2.0: CON-3 and Section 2.7.

CON-3: a hostile repository holds files that each write their own marker file if anything
imports, runs or loads them: a plain package, ``setup.py``, ``conftest.py``,
``sitecustomize.py``, ``usercustomize.py``, a ``.pth`` file, and tool configuration
(``pyproject.toml``, ``setup.cfg``, ``.pylintrc``, ``mypy.ini``) that asks Pylint and mypy to
load a repository plugin and run an init hook. The repository goes through upload, snapshot,
M5 indexing and the real STATIC tools (and, separately, M4 fix validation). No marker may
appear. What this proves: none of those CodeAudit paths ran or loaded these files. Our own
pytest never collects the uploaded repository, so the ``conftest.py`` marker guards against
CodeAudit invoking pytest or putting the folder on a search path; it doesn't prove that
every possible way of loading Python code is impossible.

SEC-7 is tested separately, because a marker only shows that nothing ran, not where files
went: escaping archives are rejected through the API and leave no file behind, the snapshot
root is inside WORKSPACE_DIR, and M5 reads files only under the snapshot root.

The GitHub snapshot is covered too (added 18 Dec 2026): a hostile repository downloaded from
GitHub runs nothing during a full scan, an escaping GitHub download is refused and leaves no
file and no workspace, and a GitHub snapshot root is inside WORKSPACE_DIR with M5 reading only
under it. GitHub is faked; nothing touches a real repository.

Worker paths not exercised here: the ARCHITECTURE, SE_STANDARDS and ML analysers, and M4's
patch and Pull Request delivery.
"""

import io
import stat
import tempfile
import zipfile
from pathlib import Path

import httpx
import pytest
from sqlalchemy import select

from app.business.services.analysis import snapshot as snapshot_service
from app.business.services.analysis.index import build_index
from app.business.services.scans.targets import select_targets
from app.business.transactions import UnitOfWork
from app.core.config import get_settings
from app.persistence.database.models import LocalRepository
from app.persistence.filesystem import workspace as fs
from app.persistence.github import client as github
from app.persistence.repositories import projects as projects_repo
from tests.functional.repository_integration.test_github import gh as gh  # noqa: F401  (fixture)
from tests.integration.static_analysis.test_static_pipeline import coverage
from tests.outside_scope.integration.test_ai_fixes import add_key, fake, fix_inline  # noqa: F401
from tests.outside_scope.integration.test_diff_scans import REPO, RepoGitHub, github_project
from tests.outside_scope.integration.test_scans import findings, inline_real, scan  # noqa: F401
from tests.outside_scope.integration.test_validation import (
    answer,
    latest,
    validate,
    validate_inline,
)

assert inline_real and fake and fix_inline and validate_inline  # fixtures used by name

EVAL = b"def run(x):\n    return eval(x)\n"


def marker_code(marker: Path) -> bytes:
    """Valid Python that leaves ``marker`` behind if it is ever imported or run."""
    return f'from pathlib import Path\n\nPath(r"{marker}").write_text("ran")\n'.encode()


def hook(marker: Path) -> str:
    """A one-line init hook (Pylint) that leaves ``marker`` behind if it runs."""
    return f"import pathlib; pathlib.Path(r'{marker}').write_text('ran')"


def hostile_repository(markers: Path) -> tuple[dict[str, bytes], dict[str, Path]]:
    """Files as bytes only: this test never imports or runs any of them."""
    m = {
        name: markers / f"{name}.ran"
        for name in (
            "setup",
            "conftest",
            "sitecustomize",
            "usercustomize",
            "pth",
            "package",
            "boom",
            "plugin",
            "pyproject_hook",
            "setup_cfg_hook",
            "pylintrc_hook",
        )
    }
    files = {
        "setup.py": marker_code(m["setup"]),
        "conftest.py": marker_code(m["conftest"]),
        "sitecustomize.py": marker_code(m["sitecustomize"]),
        "usercustomize.py": marker_code(m["usercustomize"]),
        "evil.pth": f"import pathlib; pathlib.Path(r'{m['pth']}').write_text('ran')\n".encode(),
        "app/__init__.py": marker_code(m["package"]),
        "app/boom.py": marker_code(m["boom"]),
        "app/a.py": EVAL,
        "evil_plugin.py": marker_code(m["plugin"]),
        "pyproject.toml": (
            "[tool.pylint.main]\n"
            'load-plugins = ["evil_plugin"]\n'
            f'init-hook = "{hook(m["pyproject_hook"])}"\n\n'
            "[tool.mypy]\n"
            'plugins = ["evil_plugin"]\n'
        ).encode(),
        "setup.cfg": (
            "[pylint.MASTER]\n"
            "load-plugins = evil_plugin\n"
            f"init-hook = {hook(m['setup_cfg_hook'])}\n\n"
            "[mypy]\n"
            "plugins = evil_plugin\n"
        ).encode(),
        ".pylintrc": (
            f"[MAIN]\nload-plugins = evil_plugin\ninit-hook = {hook(m['pylintrc_hook'])}\n"
        ).encode(),
        "mypy.ini": b"[mypy]\nplugins = evil_plugin.py\n",
    }
    return files, m


def zip_of(files: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, data in files.items():
            zf.writestr(name, data)
    return buf.getvalue()


def upload_hostile(client, files: dict[str, bytes]) -> int:
    repo = client.post(
        "/api/local-repositories",
        data={"name": "hostile"},
        files={"file": ("r.zip", zip_of(files), "application/zip")},
    )
    assert repo.status_code == 201, repo.text
    project = client.post(
        "/api/projects",
        json={"name": "hostile", "source_type": "LOCAL", "local_repository_id": repo.json()["id"]},
    )
    assert project.status_code == 201, project.text
    return project.json()["id"]


def ran(markers: dict[str, Path]) -> list[str]:
    return sorted(name for name, path in markers.items() if path.exists())


@pytest.fixture
def isolated_dirs(monkeypatch, tmp_path):
    """WORKSPACE_DIR, STORAGE_DIR and the system temporary folder, all under tmp_path, so a
    search for escaped files is bounded and complete."""
    dirs = {name: tmp_path / name for name in ("workspaces", "storage", "systmp")}
    for path in dirs.values():
        path.mkdir()
    monkeypatch.setattr(get_settings(), "workspace_dir", str(dirs["workspaces"]))
    monkeypatch.setattr(get_settings(), "storage_dir", str(dirs["storage"]))
    monkeypatch.setattr(tempfile, "tempdir", str(dirs["systmp"]))
    return dirs


# ------------------------------------------------------------------------------- CON-3


def test_scan_runs_no_repository_code_or_tool_configuration(user_client, inline_real, db, tmp_path):
    markers_dir = tmp_path / "markers"
    markers_dir.mkdir()
    files, markers = hostile_repository(markers_dir)
    project_id = upload_hostile(user_client, files)

    result = scan(user_client, project_id, ["STATIC"])
    assert result["status"] == "COMPLETED", result
    assert ran(markers) == []
    # M5 indexed the ordinary Python sources; STATIC analysed them with its own config.
    analysed = coverage(db, "STATIC")
    for path in ("app/__init__.py", "app/boom.py", "setup.py", "conftest.py"):
        assert analysed.get(path) == "ANALYSED", analysed
    assert ("CA-SEC-001", "app/a.py") in {(f.rule_id, f.file_path) for f in findings(db)}


def test_validation_runs_no_repository_code(
    user_client,
    fake,  # noqa: F811
    inline_real,
    fix_inline,  # noqa: F811
    validate_inline,
    db,
    tmp_path,
):
    markers_dir = tmp_path / "markers"
    markers_dir.mkdir()
    files, markers = hostile_repository(markers_dir)
    add_key(user_client)
    project_id = upload_hostile(user_client, files)
    scan(user_client, project_id, ["STATIC"])
    items = user_client.get(f"/api/projects/{project_id}/findings").json()["items"]
    (item,) = [i for i in items if i["rule_id"] == "CA-SEC-001"]
    fake["GEMINI"].replies = [answer("def run(x):\n    return int(x)")]
    fix = user_client.post(f"/api/projects/{project_id}/fixes", json={"finding_ids": [item["id"]]})
    assert fix.status_code == 202, fix.text
    (card,) = user_client.get(f"/api/projects/{project_id}/fixes").json()["items"]
    assert validate(user_client, project_id, [card["id"]]).status_code == 202
    v = latest(user_client, project_id)["validation"]
    assert v["status"] == "COMPLETED", v
    assert ran(markers) == []


# ------------------------------------------------------------------- SEC-7: extraction


def _entry(name: str, data: bytes = b"x = 1\n", file_type: int = stat.S_IFREG) -> zipfile.ZipInfo:
    info = zipfile.ZipInfo(name)
    info.external_attr = (file_type | 0o644) << 16
    info.create_system = 3  # Unix, so the file type in external_attr counts
    return info


def escaping_zip(name: str, file_type: int = stat.S_IFREG, data: bytes = b"x = 1\n") -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("app/main.py", b"print('hi')\n")
        info = _entry(name, data, file_type)
        info.filename = name  # keep the name exactly as written (no normalisation)
        zf.writestr(info, data)
    return buf.getvalue()


ESCAPES = {
    "parent": escaping_zip("../escape.py"),
    "absolute": escaping_zip("/abs/escape.py"),
    "backslash": escaping_zip("..\\win\\escape.py"),
    "symlink": escaping_zip("app/escape.py", stat.S_IFLNK, b"../../../escape.py"),
    "device": escaping_zip("app/escape.py", stat.S_IFCHR),
}


@pytest.mark.parametrize("kind", list(ESCAPES))
@pytest.mark.parametrize("as_version", [False, True], ids=["new-repository", "new-version"])
def test_escaping_archive_is_rejected_and_leaves_no_file(
    user_client, isolated_dirs, tmp_path, db, kind, as_version
):
    if as_version:
        first = user_client.post(
            "/api/local-repositories",
            data={"name": "ok"},
            files={"file": ("r.zip", zip_of({"app/main.py": b"x = 1\n"}), "application/zip")},
        )
        assert first.status_code == 201, first.text
        response = user_client.post(
            f"/api/local-repositories/{first.json()['id']}/versions",
            files={"file": ("r.zip", ESCAPES[kind], "application/zip")},
        )
    else:
        response = user_client.post(
            "/api/local-repositories",
            data={"name": "escape"},
            files={"file": ("r.zip", ESCAPES[kind], "application/zip")},
        )
    assert response.status_code == 422, response.text
    assert response.json()["detail"]["code"] == "archive_rejected"
    assert response.json()["detail"]["message"] in (
        "This archive contains unsafe file paths.",
        "This archive contains links, which are not allowed.",
    )
    assert list(tmp_path.rglob("escape.py")) == []
    assert not Path("/abs/escape.py").exists()
    db.expire_all()
    assert db.scalar(select(LocalRepository).where(LocalRepository.name == "escape")) is None


# ---------------------------------------------------- SEC-7: snapshot and M5 reads


def _local_snapshot(client, db, files: dict[str, bytes]) -> snapshot_service.Snapshot:
    project_id = upload_hostile(client, files)
    uow = UnitOfWork(db)
    project = projects_repo.get(uow, project_id)
    return snapshot_service.prepare(uow, project)


def _inside(path: Path, root: Path) -> bool:
    path, root = path.resolve(), root.resolve()
    return path == root or root in path.parents


def test_snapshot_root_is_inside_the_workspace_and_m5_reads_only_there(
    user_client, isolated_dirs, db
):
    snap = _local_snapshot(user_client, db, {"app/a.py": EVAL, "app/pkg/b.py": b"y = 2\n"})
    try:
        assert _inside(snap.root, isolated_dirs["workspaces"])
        assert _inside(snap.workspace, isolated_dirs["workspaces"])
        index = build_index(snap.root, select_targets(snap.root, []).target_files)
        assert {m.path for m in index.modules.values()} == {"app/a.py", "app/pkg/b.py"}
        for module in index.modules.values():
            assert _inside(snap.root / module.path, snap.root)
    finally:
        snap.cleanup()
    assert not snap.workspace.exists()


def test_relative_import_above_the_root_reads_nothing_outside(
    user_client, isolated_dirs, db, monkeypatch
):
    outside = isolated_dirs["workspaces"] / "secret.py"
    outside.write_text("KEY = 'outside the snapshot'\n")
    snap = _local_snapshot(
        user_client,
        db,
        {
            "app/a.py": b"from ...... import secret\nfrom ......secret import KEY\n",
            "app/b.py": b"from ..workspaces import secret\n",
        },
    )
    read = []
    real_read = fs.read_bytes

    def recording_read(path: Path) -> bytes:
        read.append(Path(path))
        return real_read(path)

    monkeypatch.setattr(fs, "read_bytes", recording_read)
    try:
        index = build_index(snap.root, select_targets(snap.root, []).target_files)
        assert read, "M5 read the files through the persistence function"
        assert all(_inside(p, snap.root) for p in read), read
        for module in index.modules.values():
            assert _inside(snap.root / module.path, snap.root)
        # Imports that climb above the root resolve to no repository module.
        assert index.get_import_graph().number_of_edges() == 0
    finally:
        snap.cleanup()


# -------------------------------------------------------------- the GitHub snapshot

TOP = "acme-labs-payments-service-aaaaaaa"  # GitHub's zipball puts everything in one folder


class ZipballGitHub(RepoGitHub):
    """The diff-scan fake, but the zipball is whatever the test sets."""

    def __init__(self):
        super().__init__()
        self.zipball = b""

    def __call__(self, request):
        if request.url.path.startswith(f"/repos/{REPO}/zipball/"):
            return httpx.Response(200, content=self.zipball)
        return super().__call__(request)


@pytest.fixture
def zip_gh(gh):  # noqa: F811
    fake = ZipballGitHub()
    github.set_transport(httpx.MockTransport(fake))
    return fake


def _github_snapshot(client, db) -> snapshot_service.Snapshot:
    project_id = github_project(client)
    uow = UnitOfWork(db)
    return snapshot_service.prepare(uow, projects_repo.get(uow, project_id))


def test_github_snapshot_runs_no_repository_code(user_client, zip_gh, inline_real, db, tmp_path):
    """CON-3 on the GitHub path: the same hostile files, downloaded from GitHub."""
    markers_dir = tmp_path / "markers"
    markers_dir.mkdir()
    files, markers = hostile_repository(markers_dir)
    zip_gh.zipball = zip_of({f"{TOP}/{name}": data for name, data in files.items()})
    project_id = github_project(user_client)

    result = scan(user_client, project_id, ["STATIC"])
    assert result["status"] == "COMPLETED", result
    assert ran(markers) == []
    analysed = coverage(db, "STATIC")
    for path in ("app/__init__.py", "app/boom.py", "setup.py", "conftest.py"):
        assert analysed.get(path) == "ANALYSED", analysed


@pytest.mark.parametrize("kind", list(ESCAPES))
def test_escaping_github_download_is_refused_and_leaves_no_file(
    user_client, zip_gh, isolated_dirs, tmp_path, db, kind
):
    """SEC-7 on the GitHub path: GitHub's archive is untrusted too."""
    zip_gh.zipball = ESCAPES[kind]
    with pytest.raises(snapshot_service.SnapshotError) as raised:
        _github_snapshot(user_client, db)
    assert str(raised.value) in (
        "This archive contains unsafe file paths.",
        "This archive contains links, which are not allowed.",
    )
    assert list(tmp_path.rglob("escape.py")) == []
    assert not Path("/abs/escape.py").exists()
    assert list(isolated_dirs["workspaces"].iterdir()) == []  # the workspace was removed


def test_github_snapshot_root_is_inside_the_workspace_and_m5_reads_only_there(
    user_client, zip_gh, isolated_dirs, db, monkeypatch
):
    zip_gh.zipball = zip_of({f"{TOP}/app/a.py": EVAL, f"{TOP}/app/pkg/b.py": b"y = 2\n"})
    snap = _github_snapshot(user_client, db)
    read = []
    real_read = fs.read_bytes

    def recording_read(path: Path) -> bytes:
        read.append(Path(path))
        return real_read(path)

    monkeypatch.setattr(fs, "read_bytes", recording_read)
    try:
        assert snap.root.name == TOP
        assert _inside(snap.root, snap.workspace)
        assert _inside(snap.workspace, isolated_dirs["workspaces"])
        index = build_index(snap.root, select_targets(snap.root, []).target_files)
        assert {m.path for m in index.modules.values()} == {"app/a.py", "app/pkg/b.py"}
        assert read and all(_inside(p, snap.root) for p in read), read
    finally:
        snap.cleanup()
    assert not snap.workspace.exists()
