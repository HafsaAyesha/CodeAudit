"""Temporary workspaces and writes to local disk.

Uploads, snapshots, validations and patches work in a private temporary directory that is
removed afterwards; nothing in it is ever executed."""

import os
import shutil
import tempfile
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import BinaryIO

from app.core.config import get_settings


@contextmanager
def temporary_directory(prefix: str, in_workspace: bool = False) -> Iterator[Path]:
    """A new empty directory, deleted on exit. ``in_workspace`` puts it under WORKSPACE_DIR."""
    root = None
    if in_workspace:
        root = Path(get_settings().workspace_dir)
        root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=prefix, dir=root) as tmp:
        yield Path(tmp)


def receive_stream(content: BinaryIO, dest: Path, max_bytes: int) -> Path:
    """Copy a stream to ``dest`` in 1 MB chunks; ValueError as soon as it passes the limit."""
    size = 0
    with open(dest, "wb") as out:
        while chunk := content.read(1024 * 1024):
            size += len(chunk)
            if size > max_bytes:
                raise ValueError("too large")
            out.write(chunk)
    return dest


def copy_tree(src: Path, dest: Path) -> None:
    shutil.copytree(src, dest, symlinks=False)


def remove_tree(path: Path) -> None:
    shutil.rmtree(path, ignore_errors=True)


def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace")


def read_bytes(path: Path) -> bytes:
    return path.read_bytes()


def exists(path: Path) -> bool:
    return path.exists()


def read_source(path: Path) -> str:
    """A source file's text, strictly UTF-8 (a leading byte-order mark is dropped)."""
    return path.read_text(encoding="utf-8-sig")


def is_regular_file(path: Path) -> bool:
    """True for a regular file that is not a symbolic link."""
    return path.is_file() and not path.is_symlink()


def write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def new_workspace(prefix: str) -> Path:
    """A new directory under WORKSPACE_DIR that the caller removes with ``remove_tree``."""
    base = Path(get_settings().workspace_dir)
    base.mkdir(parents=True, exist_ok=True)
    return Path(tempfile.mkdtemp(prefix=prefix, dir=base))


def workspace_free_mb() -> int:
    """Free space in MB on the disk that holds WORKSPACE_DIR, where snapshots are written."""
    base = Path(get_settings().workspace_dir)
    base.mkdir(parents=True, exist_ok=True)
    return shutil.disk_usage(base).free // (1024 * 1024)


def single_top_folder(path: Path) -> Path:
    """The only entry of ``path`` when it is one folder (as in GitHub zipballs)."""
    entries = list(path.iterdir())
    if len(entries) == 1 and entries[0].is_dir():
        return entries[0]
    return path


def walk_files(
    root: Path, keep_dir: Callable[[str], bool], keep_file: Callable[[str], bool]
) -> list[tuple[str, int]]:
    """Relative POSIX paths and sizes of regular files under ``root``, in a stable order.

    Symbolic links are never followed or listed. A directory ``keep_dir`` rejects is pruned,
    so its contents are never even listed."""
    found: list[tuple[str, int]] = []
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        rel_dir = Path(dirpath).relative_to(root).as_posix()
        rel_dir = "" if rel_dir == "." else rel_dir
        dirnames[:] = sorted(
            d
            for d in dirnames
            if keep_dir(f"{rel_dir}/{d}" if rel_dir else d) and not Path(dirpath, d).is_symlink()
        )
        for name in sorted(filenames):
            rel = f"{rel_dir}/{name}" if rel_dir else name
            full = Path(dirpath, name)
            if full.is_symlink() or not keep_file(rel):
                continue
            found.append((rel, full.stat().st_size))
    return found


def delete_file(path: Path) -> None:
    path.unlink(missing_ok=True)
