"""Workspace cleanup and the start-up sweep (M6 Phase 4B; Table 2.20 Workflow Ended)."""

import logging
import os
import shutil
import time
from pathlib import Path

import pytest
from celery.signals import worker_ready

from app.business.workflows import maintenance
from app.core.config import get_settings
from app.persistence.filesystem import workspace as fs
from app.workers.tasks import system as system_tasks


@pytest.fixture
def dirs(monkeypatch, tmp_path) -> dict[str, Path]:
    found = {"workspaces": tmp_path / "workspaces", "storage": tmp_path / "storage"}
    for path in found.values():
        path.mkdir()
    monkeypatch.setattr(get_settings(), "workspace_dir", str(found["workspaces"]))
    monkeypatch.setattr(get_settings(), "storage_dir", str(found["storage"]))
    monkeypatch.setattr(fs, "CLEANUP_RETRY_SECONDS", 0)
    return found


def folder(parent: Path, name: str, minutes_old: float = 0) -> Path:
    path = parent / name
    (path / "repo").mkdir(parents=True)
    (path / "repo" / "a.py").write_text("x = 1\n")
    if minutes_old:
        old = time.time() - minutes_old * 60
        os.utime(path, (old, old))
    return path


def failing_rmtree(times: int):
    """shutil.rmtree that raises PermissionError ``times`` times, then deletes."""
    real = shutil.rmtree
    calls = {"n": 0}

    def rmtree(path, *args, **kwargs):
        calls["n"] += 1
        if calls["n"] <= times:
            raise PermissionError(13, "Permission denied", str(path))
        return real(path, *args, **kwargs)

    return rmtree, calls


# ------------------------------------------------------------------ remove_tree


def test_remove_tree_deletes_a_workspace(dirs):
    path = folder(dirs["workspaces"], "scan-a")
    assert fs.remove_tree(path) is True
    assert not path.exists()


def test_remove_tree_retries_once_and_logs(dirs, monkeypatch, caplog):
    """ATC-20."""
    path = folder(dirs["workspaces"], "scan-a")
    rmtree, calls = failing_rmtree(1)
    monkeypatch.setattr(fs.shutil, "rmtree", rmtree)
    with caplog.at_level(logging.WARNING, logger=fs.__name__):
        assert fs.remove_tree(path) is True
    assert calls["n"] == 2
    assert not path.exists()
    warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warnings) == 1 and str(path) in warnings[0].getMessage()
    assert not [r for r in caplog.records if r.levelno >= logging.ERROR]


def test_remove_tree_logs_an_error_after_two_failures(dirs, monkeypatch, caplog):
    path = folder(dirs["workspaces"], "scan-a")
    rmtree, calls = failing_rmtree(2)
    monkeypatch.setattr(fs.shutil, "rmtree", rmtree)
    with caplog.at_level(logging.WARNING, logger=fs.__name__):
        assert fs.remove_tree(path) is False  # nothing raised
    assert calls["n"] == 2
    assert path.exists()
    levels = [r.levelno for r in caplog.records]
    assert levels == [logging.WARNING, logging.ERROR]
    assert all(str(path) in r.getMessage() for r in caplog.records)


def test_remove_tree_of_a_missing_path_is_fine(dirs, caplog):
    with caplog.at_level(logging.WARNING, logger=fs.__name__):
        assert fs.remove_tree(dirs["workspaces"] / "scan-gone") is True
    assert caplog.records == []


# ------------------------------------------------------------------ start-up sweep


def test_sweep_deletes_old_workspaces(dirs, caplog):
    old = folder(dirs["workspaces"], "scan-old", minutes_old=46)
    with caplog.at_level(logging.INFO, logger=maintenance.__name__):
        assert maintenance.sweep_stale_workspaces() == 1
    assert not old.exists()
    messages = [r.getMessage() for r in caplog.records]
    assert "Deleted stale workspace scan-old." in messages
    assert "Start-up sweep deleted 1 stale workspace(s)." in messages


def test_sweep_keeps_fresh_workspaces(dirs):
    fresh = folder(dirs["workspaces"], "scan-fresh", minutes_old=10)
    old = folder(dirs["workspaces"], "scan-old", minutes_old=46)
    assert fs.remove_stale_workspaces(maintenance.STALE_WORKSPACE_SECONDS) == [old]
    assert fresh.exists() and not old.exists()


def test_sweep_reports_only_deleted_folders(dirs, monkeypatch, caplog):
    stuck = folder(dirs["workspaces"], "scan-a-stuck", minutes_old=50)
    gone = folder(dirs["workspaces"], "scan-b-gone", minutes_old=50)
    real = shutil.rmtree

    def rmtree(path, *args, **kwargs):
        if Path(path) == stuck:
            raise PermissionError(13, "Permission denied", str(path))
        return real(path, *args, **kwargs)

    monkeypatch.setattr(fs.shutil, "rmtree", rmtree)
    with caplog.at_level(logging.WARNING, logger=fs.__name__):
        removed = fs.remove_stale_workspaces(maintenance.STALE_WORKSPACE_SECONDS)
    assert removed == [gone]
    assert stuck.exists()
    errors = [r for r in caplog.records if r.levelno == logging.ERROR]
    assert len(errors) == 1 and str(stuck) in errors[0].getMessage()


def test_sweep_never_leaves_workspace_dir(dirs, tmp_path):
    outside = folder(tmp_path, "outside", minutes_old=60)
    link = dirs["workspaces"] / "scan-link"
    link.symlink_to(outside, target_is_directory=True)
    old_file = dirs["workspaces"] / "notes.txt"
    old_file.write_text("keep")
    old = time.time() - 60 * 60
    os.utime(old_file, (old, old))
    os.utime(link, (old, old), follow_symlinks=False)

    assert fs.remove_stale_workspaces(maintenance.STALE_WORKSPACE_SECONDS) == []
    assert (outside / "repo" / "a.py").exists()
    assert link.is_symlink()
    assert old_file.read_text() == "keep"


def test_sweep_keeps_stored_archives(dirs, monkeypatch):
    monkeypatch.setattr(get_settings(), "storage_backend", "local")
    archive = dirs["storage"] / "local" / "1" / "1" / "v1.zip"
    archive.parent.mkdir(parents=True)
    archive.write_bytes(b"PK archive")
    old = time.time() - 60 * 60
    for path in (archive, archive.parent, dirs["storage"]):
        os.utime(path, (old, old))
    folder(dirs["workspaces"], "scan-old", minutes_old=46)

    assert maintenance.sweep_stale_workspaces() == 1
    assert archive.read_bytes() == b"PK archive"


def test_sweep_without_a_workspace_dir_does_nothing(dirs, monkeypatch, tmp_path):
    monkeypatch.setattr(get_settings(), "workspace_dir", str(tmp_path / "missing"))
    assert fs.remove_stale_workspaces(0) == []


def test_worker_start_runs_the_sweep(monkeypatch):
    """The worker_ready handler (main worker process, before any task) runs the sweep."""
    calls = []
    monkeypatch.setattr(maintenance, "sweep_stale_workspaces", lambda: calls.append(1) or 0)
    worker_ready.send(sender=None)
    assert calls == [1]
    assert system_tasks.sweep_workspaces_on_start in [
        receiver() for _, receiver in worker_ready.receivers
    ]
