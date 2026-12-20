"""The diff-aware change set built in M6 (M6 Phase 6B; FR10.5, FE-3).

Table 2.20, Revision Comparison Requested: "Determine added, modified, deleted and renamed
files between the base and head revisions. GitHub projects only. Excluded files are
dropped." GitHub answers from a fake compare response; the connection is a stand-in.
"""

from types import SimpleNamespace

import httpx
import pytest

from app.business.services.analysis.snapshot import SnapshotError
from app.business.services.repositories import changes
from app.business.workflows import scan as scan_workflow
from app.persistence.github import client as github

PROJECT = SimpleNamespace(user_id=1, github_repo_full_name="o/r")
CONNECTION = SimpleNamespace(installation_id=42, status="CONNECTED")


def entry(path: str, status: str = "modified", previous: str | None = None, patch: str = ""):
    e = {"filename": path, "status": status, "patch": patch}
    if previous is not None:
        e["previous_filename"] = previous
    return e


@pytest.fixture
def compare(monkeypatch):
    """The compare answer to send (`files`) and the requests GitHub received."""
    monkeypatch.setattr(changes.github_connections, "for_user", lambda uow, user_id: CONNECTION)
    monkeypatch.setattr(github, "installation_token", lambda installation_id: "t")
    state = SimpleNamespace(files=[], requests=[])

    def handler(request: httpx.Request) -> httpx.Response:
        state.requests.append(request)
        return httpx.Response(200, json={"files": state.files})

    github.set_transport(httpx.MockTransport(handler))
    yield state
    github.set_transport(None)


def changed(exclusions=()) -> list[github.ChangedFile]:
    return changes.changed_files(None, PROJECT, "a" * 40, "b" * 40, list(exclusions))


def by_path(files) -> dict[str, tuple[str, str | None]]:
    return {f.path: (f.status, f.previous_path) for f in files}


# ------------------------------------------------------------------ statuses and renames


def test_all_statuses_are_kept_with_old_paths(compare):
    compare.files = [
        entry("app/new.py", "added", patch="@@ -0,0 +1 @@\n+x = 1"),
        entry("app/edit.py", "modified"),
        entry("app/gone.py", "removed"),
        entry("app/after.py", "renamed", previous="app/before.py"),
        entry("app/copy.py", "copied", previous="app/edit.py"),
        entry("app/mode.py", "changed"),
        entry("app/same.py", "unchanged"),
    ]
    files = changed()
    assert by_path(files) == {
        "app/new.py": ("added", None),
        "app/edit.py": ("modified", None),
        "app/gone.py": ("removed", None),
        "app/after.py": ("renamed", "app/before.py"),
        "app/copy.py": ("added", "app/edit.py"),  # copied becomes added
        "app/mode.py": ("modified", None),  # changed (mode only) becomes modified
    }
    assert files[0].added_lines == {1}


def test_rename_in_the_same_folder(compare):
    compare.files = [entry("app/b.py", "renamed", previous="app/a.py")]
    assert by_path(changed()) == {"app/b.py": ("renamed", "app/a.py")}


def test_rename_to_another_folder(compare):
    compare.files = [entry("lib/core/a.py", "renamed", previous="app/a.py")]
    assert by_path(changed()) == {"lib/core/a.py": ("renamed", "app/a.py")}


# ------------------------------------------------------------------ the rename/exclusion table


def test_rename_with_both_paths_included_is_kept(compare):
    compare.files = [entry("app/b.py", "renamed", previous="app/a.py")]
    assert [f.path for f in changed(["legacy"])] == ["app/b.py"]


def test_rename_out_of_an_excluded_folder_is_kept(compare):
    # M5 indexes the new path.
    compare.files = [entry("app/a.py", "renamed", previous="legacy/a.py")]
    assert [f.path for f in changed(["legacy"])] == ["app/a.py"]


def test_rename_into_an_excluded_folder_is_kept(compare):
    # M5 drops the old entry; nothing is analysed.
    compare.files = [entry("legacy/a.py", "renamed", previous="app/a.py")]
    assert [f.path for f in changed(["legacy"])] == ["legacy/a.py"]


def test_rename_with_both_paths_excluded_is_dropped(compare):
    compare.files = [entry("legacy/new/a.py", "renamed", previous="legacy/old/a.py")]
    assert changed(["legacy"]) == []


def test_excluded_modified_file_is_dropped(compare):
    compare.files = [entry("venv/lib.py"), entry("tests/fixtures/x.py", "added"), entry("a.py")]
    assert [f.path for f in changed(["venv", "tests/fixtures/**"])] == ["a.py"]


def test_removed_python_and_non_python_files_are_kept(compare):
    compare.files = [
        entry("app/old.py", "removed"),
        entry("README.md"),
        entry("docs/guide.rst", "removed"),
    ]
    assert by_path(changed()) == {
        "app/old.py": ("removed", None),
        "README.md": ("modified", None),
        "docs/guide.rst": ("removed", None),
    }


def test_excluded_new_path_rename_is_returned_but_not_analysed(compare):
    compare.files = [
        entry("legacy/a.py", "renamed", previous="app/a.py"),
        entry("app/b.py", "renamed", previous="app/old_b.py"),
        entry("app/c.py", "removed"),
        entry("README.md"),
    ]
    returned = changed(["legacy"])
    assert {f.path for f in returned} == {"legacy/a.py", "app/b.py", "app/c.py", "README.md"}
    # M7 alone decides targets: added, modified and renamed Python files not excluded.
    assert set(scan_workflow._analysis_targets(returned, ["legacy"])) == {"app/b.py"}


# ------------------------------------------------------------------ GitHub's 300-file limit


def test_300_files_fails_clearly(compare):
    compare.files = [entry(f"app/m{i}.py") for i in range(300)]
    with pytest.raises(SnapshotError) as raised:
        changed()
    assert str(raised.value) == (
        "Too many changed files for a diff-aware scan: GitHub reports at most 300. Run a full scan."
    )


def test_more_than_300_files_fails_clearly(compare):
    """ATC-17."""
    compare.files = [entry(f"app/m{i}.py") for i in range(301)]
    with pytest.raises(SnapshotError, match="GitHub reports at most 300"):
        changed()


def test_300_entries_fail_even_when_exclusions_leave_fewer(compare):
    compare.files = [entry(f"venv/m{i}.py") for i in range(299)] + [entry("a.py")]
    with pytest.raises(SnapshotError, match="at most 300"):
        changed(["venv"])  # the list GitHub sent may already be cut


def test_299_files_is_fine(compare):
    """ATC-16."""
    compare.files = [entry(f"app/m{i}.py") for i in range(299)]
    assert len(changed()) == 299


def test_compare_sends_no_paging_parameters(compare):
    changed()
    [request] = compare.requests
    assert request.url.path == f"/repos/o/r/compare/{'a' * 40}...{'b' * 40}"
    assert "per_page" not in request.url.params and "page" not in request.url.params


def test_one_compare_request_only(compare):
    compare.files = [entry(f"app/m{i}.py") for i in range(100)]  # a full "page" of 100
    assert len(changed()) == 100
    assert len(compare.requests) == 1


# ------------------------------------------------------------------ connection and errors


def test_invalid_connection_is_refused_without_asking_github(compare, monkeypatch):
    invalid = SimpleNamespace(installation_id=42, status="INVALID")
    monkeypatch.setattr(changes.github_connections, "for_user", lambda uow, user_id: invalid)
    with pytest.raises(SnapshotError, match="GitHub authorization required."):
        changed()
    assert compare.requests == []


# ------------------------------------------------------------------ line-level diff present?


def test_a_file_without_a_patch_is_marked_as_lines_unknown(compare):
    """GitHub leaves out `patch` for a diff too large to show and for a pure rename; the
    changed lines are then unknown, not empty (used to explain skipped PR comments)."""
    compare.files = [
        entry("app/small.py", patch="@@ -1 +1 @@\n-x = 0\n+x = 1"),
        {"filename": "app/huge.py", "status": "modified"},
        {"filename": "app/moved.py", "status": "renamed", "previous_filename": "app/old.py"},
    ]
    assert {f.path: f.has_patch for f in changed()} == {
        "app/small.py": True,
        "app/huge.py": False,
        "app/moved.py": False,
    }


def test_skipped_warning_names_up_to_three_files():
    skipped = [SimpleNamespace(file_path=f"app/{c}.py") for c in "edcba"] + [
        SimpleNamespace(file_path="app/a.py")
    ]
    warning = scan_workflow._comments_skipped_warning(skipped, 42)
    assert warning == {
        "type": "PR_COMMENTS_SKIPPED",
        "message": "6 findings not posted to #42: GitHub sent no line-level changes for "
        "app/a.py, app/b.py, app/c.py and 2 more.",
    }
