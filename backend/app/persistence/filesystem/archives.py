"""ZIP archive checks and safe extraction (FR3.17, FR10.1, FR10.2, SEC-7).

An archive is accepted only if it is a readable ZIP, every entry stays inside the target
folder, it contains no links or special files, its extracted size is at most 50 MB and it holds
between 1 and 500 Python files. Nothing inside it is ever executed.
"""

import os
import stat
import zipfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from app.core.config import get_settings


class ArchiveRejected(Exception):
    """The archive breaks an upload rule; the message is shown to the user (E3.21)."""


@dataclass
class ArchiveInfo:
    archive_size_bytes: int
    extracted_size_bytes: int
    python_file_count: int


def _entry_is_symlink(info: zipfile.ZipInfo) -> bool:
    """True for symlinks and other special files (devices, FIFOs, sockets).

    Entries written without Unix file-type bits (common on Windows) count as regular files.
    """
    file_type = stat.S_IFMT(info.external_attr >> 16)
    return file_type not in (0, stat.S_IFREG, stat.S_IFDIR)


def _safe_relative(name: str) -> PurePosixPath:
    """Return the entry's relative path, or raise if it could escape the target folder."""
    normalised = name.replace("\\", "/")
    path = PurePosixPath(normalised)
    if (
        normalised.startswith("/")
        or (len(normalised) > 1 and normalised[1] == ":")  # Windows drive letter
        or any(part == ".." for part in path.parts)
        or "\x00" in normalised
    ):
        raise ArchiveRejected("This archive contains unsafe file paths.")
    return path


def inspect_archive(path: Path) -> ArchiveInfo:
    """Check every rule without extracting anything."""
    settings = get_settings()
    size = path.stat().st_size
    if size > settings.upload_max_bytes:
        raise ArchiveRejected("This archive is larger than 50 MB.")
    if not zipfile.is_zipfile(path):
        raise ArchiveRejected("This file is not a valid ZIP archive.")
    try:
        with zipfile.ZipFile(path) as zf:
            entries = zf.infolist()
            if len(entries) > settings.upload_max_entries:
                raise ArchiveRejected("This archive contains too many files.")
            total = 0
            python_files = 0
            for info in entries:
                _safe_relative(info.filename)
                if _entry_is_symlink(info):
                    raise ArchiveRejected("This archive contains links, which are not allowed.")
                if info.flag_bits & 0x1:
                    raise ArchiveRejected("Encrypted archives are not supported.")
                if info.is_dir():
                    continue
                total += info.file_size
                if total > settings.upload_max_bytes:
                    raise ArchiveRejected("This archive is larger than 50 MB when extracted.")
                if info.filename.lower().endswith(".py"):
                    python_files += 1
            bad = zf.testzip()
            if bad is not None:
                raise ArchiveRejected("This archive is corrupt.")
    except zipfile.BadZipFile as exc:
        raise ArchiveRejected("This archive is corrupt.") from exc
    except (RuntimeError, NotImplementedError) as exc:  # encrypted or unsupported compression
        raise ArchiveRejected("This archive uses an unsupported format.") from exc
    if python_files == 0:
        raise ArchiveRejected("This archive contains no Python files.")
    if python_files > settings.upload_max_python_files:
        raise ArchiveRejected(
            f"This archive contains {python_files} Python files; the limit is "
            f"{settings.upload_max_python_files}."
        )
    return ArchiveInfo(size, total, python_files)


def list_entries(path: Path) -> list[str]:
    """Entry names of a ZIP archive, without extracting it."""
    with zipfile.ZipFile(path) as zf:
        return zf.namelist()


def read_text_entries(path: Path, wanted: set[str]) -> dict[str, str]:
    """The UTF-8 text of the wanted entries (by normalised path) that the archive holds."""
    with zipfile.ZipFile(path) as zf:
        names = {n.replace("\\", "/").removeprefix("./"): n for n in zf.namelist()}
        return {p: zf.read(names[p]).decode("utf-8-sig") for p in wanted if p in names}


def safe_extract(archive: Path, dest: Path, max_bytes: int | None = None) -> None:
    """Extract into dest, re-checking every entry and the real size written (zip-bomb safe)."""
    limit = max_bytes if max_bytes is not None else get_settings().upload_max_bytes
    dest = dest.resolve()
    dest.mkdir(parents=True, exist_ok=True)
    written = 0
    with zipfile.ZipFile(archive) as zf:
        for info in zf.infolist():
            rel = _safe_relative(info.filename)
            if _entry_is_symlink(info):
                raise ArchiveRejected("This archive contains links, which are not allowed.")
            target = (dest / rel).resolve()
            if target != dest and dest not in target.parents:
                raise ArchiveRejected("This archive contains unsafe file paths.")
            if info.is_dir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(info) as src, open(target, "wb") as out:
                while chunk := src.read(64 * 1024):
                    written += len(chunk)
                    if written > limit:
                        raise ArchiveRejected("This archive is larger than 50 MB when extracted.")
                    out.write(chunk)
            os.chmod(target, 0o644)  # never executable
