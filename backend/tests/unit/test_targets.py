"""Scan target selection (M7, FR12.3): exclusions and the limits after exclusions.

Moved out of the M6 snapshot in M6 Phase 4A; the messages are unchanged."""

from pathlib import Path

import pytest

from app.business.rules.catalogue import DEFAULT_EXCLUSIONS
from app.business.services.analysis.snapshot import SnapshotError
from app.business.services.scans.targets import TargetSelection, select_targets
from app.core.config import get_settings


def tree(root: Path, files: dict[str, str]) -> Path:
    for rel, text in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    return root


def test_default_and_user_exclusions_are_applied(tmp_path):
    root = tree(
        tmp_path,
        {
            "app/a.py": "x = 1\n",
            "app/generated/g.py": "x = 2\n",
            ".venv/lib/site.py": "x = 3\n",
            "tests/test_a.py": "x = 4\n",
            "README.md": "hi\n",
        },
    )
    everything = select_targets(root, [])
    assert everything.target_files == [
        ".venv/lib/site.py",
        "app/a.py",
        "app/generated/g.py",
        "tests/test_a.py",
    ]
    defaults = select_targets(root, list(DEFAULT_EXCLUSIONS))
    assert ".venv/lib/site.py" not in defaults.target_files
    user = select_targets(root, [*DEFAULT_EXCLUSIONS, "app/generated/", "tests/"])
    assert user.target_files == ["app/a.py"]


def test_targets_are_sorted_and_size_counts_every_non_excluded_file(tmp_path):
    root = tree(
        tmp_path,
        {
            "b.py": "bb\n",
            "a.py": "a\n",
            "pkg/c.py": "ccc\n",
            "data.txt": "1234\n",
            "skip/x.py": "9",
        },
    )
    selection = select_targets(root, ["skip/"])
    assert selection == TargetSelection(
        target_files=["a.py", "b.py", "pkg/c.py"],
        extracted_size=len("bb\n") + len("a\n") + len("ccc\n") + len("1234\n"),
        python_file_count=3,
    )


def test_too_large_after_exclusions(tmp_path, monkeypatch):
    monkeypatch.setattr(get_settings(), "upload_max_bytes", 10)
    root = tree(tmp_path, {"a.py": "x = 1\n", "big.txt": "y" * 20, "vendor/huge.bin": "z" * 99})
    with pytest.raises(SnapshotError) as exc:
        select_targets(root, ["vendor/"])
    assert str(exc.value) == "The repository is larger than 50 MB after exclusions."
    assert select_targets(root, ["vendor/", "big.txt"]).extracted_size == 6


def test_too_many_python_files_after_exclusions(tmp_path, monkeypatch):
    monkeypatch.setattr(get_settings(), "upload_max_python_files", 2)
    root = tree(tmp_path, {"a.py": "", "b.py": "", "c.py": "", "old/d.py": ""})
    with pytest.raises(SnapshotError) as exc:
        select_targets(root, [])
    assert str(exc.value) == "The repository has 4 Python files after exclusions; the limit is 2."
    with pytest.raises(SnapshotError, match="has 3 Python files"):
        select_targets(root, ["old/"])


def test_no_python_files_after_exclusions(tmp_path):
    root = tree(tmp_path, {"app/a.py": "x = 1\n", "README.md": "hi\n"})
    with pytest.raises(SnapshotError) as exc:
        select_targets(root, ["app/"])
    assert str(exc.value) == "No Python files to analyse after exclusions."


def test_size_is_checked_before_the_python_count(tmp_path, monkeypatch):
    """The order of the three checks is kept: size, then count, then none left."""
    monkeypatch.setattr(get_settings(), "upload_max_bytes", 1)
    monkeypatch.setattr(get_settings(), "upload_max_python_files", 1)
    root = tree(tmp_path, {"a.py": "x = 1\n", "b.py": "y = 2\n"})
    with pytest.raises(SnapshotError, match="larger than 50 MB"):
        select_targets(root, [])


def test_exactly_at_both_limits_is_accepted(tmp_path, monkeypatch):
    """FR12.3 says "at most": a repository exactly at the size and Python-file limits is
    analysed; one byte or one file more is refused."""
    files = {"a.py": "x = 1\n", "b.py": "y = 2\n", "notes.txt": "abc\n"}
    root = tree(tmp_path, files)
    size = sum(len(text) for text in files.values())
    monkeypatch.setattr(get_settings(), "upload_max_bytes", size)
    monkeypatch.setattr(get_settings(), "upload_max_python_files", 2)
    selection = select_targets(root, [])
    assert (selection.extracted_size, selection.python_file_count) == (size, 2)

    monkeypatch.setattr(get_settings(), "upload_max_bytes", size - 1)
    with pytest.raises(SnapshotError, match="larger than 50 MB"):
        select_targets(root, [])
    monkeypatch.setattr(get_settings(), "upload_max_bytes", size)
    monkeypatch.setattr(get_settings(), "upload_max_python_files", 1)
    with pytest.raises(SnapshotError, match="has 2 Python files"):
        select_targets(root, [])
