"""Repository Storage, local backend: writes are atomic (M5 Phase 8A)."""

import shutil
from pathlib import Path

import pytest

from app.persistence.storage import file_store
from app.persistence.storage.file_store import LocalFileStore


def test_local_store_put_is_atomic(tmp_path: Path, monkeypatch):
    store = LocalFileStore(str(tmp_path / "store"))
    old, new = tmp_path / "old", tmp_path / "new"
    old.write_bytes(b"old index")
    new.write_bytes(b"new index " * 1000)
    store.put("index/1/2/index.json", old)
    real_copy = shutil.copyfile

    def interrupted(src, dst):
        real_copy(src, dst)
        Path(dst).write_bytes(b"half")  # part of the file was written, then it stopped
        raise OSError("disk full")

    monkeypatch.setattr(file_store.shutil, "copyfile", interrupted)
    with pytest.raises(OSError):
        store.put("index/1/2/index.json", new)
    monkeypatch.setattr(file_store.shutil, "copyfile", real_copy)

    assert file_store.get_bytes(store, "index/1/2/index.json") == b"old index"
    assert store.keys("index/1/2/") == ["index/1/2/index.json"]  # no temporary file left
    store.put("index/1/2/index.json", new)
    assert file_store.get_bytes(store, "index/1/2/index.json") == new.read_bytes()
    assert store.keys("index/1/2/") == ["index/1/2/index.json"]
