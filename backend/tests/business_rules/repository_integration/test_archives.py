import io
import stat
import zipfile
from pathlib import Path

import pytest

from app.business.services.scans.targets import select_targets
from app.persistence.filesystem.archives import ArchiveRejected, inspect_archive, safe_extract


def make_zip(path: Path, files: dict[str, bytes], symlink: str | None = None) -> Path:
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, data in files.items():
            zf.writestr(name, data)
        if symlink:
            info = zipfile.ZipInfo(symlink)
            info.external_attr = (stat.S_IFLNK | 0o777) << 16
            zf.writestr(info, "/etc/passwd")
    return path


class _small_limit:
    upload_max_bytes = 1000
    upload_max_python_files = 500
    upload_max_entries = 20000


# ---- SRS cases (FR3.17, FR10.2)


def test_rejects_non_zip(tmp_path):
    """ATC-74."""
    path = tmp_path / "a.zip"
    path.write_bytes(b"not a zip")
    with pytest.raises(ArchiveRejected, match="not a valid ZIP"):
        inspect_archive(path)


def test_rejects_corrupt_member(tmp_path):
    archive = make_zip(tmp_path / "a.zip", {"a.py": b"print('hello world')\n" * 50})
    data = bytearray(archive.read_bytes())
    data[60] ^= 0xFF  # flip a byte inside the compressed data
    archive.write_bytes(bytes(data))
    with pytest.raises(ArchiveRejected):
        inspect_archive(archive)


def test_truncated_archive_is_rejected(tmp_path):
    archive = make_zip(tmp_path / "r.zip", {"app/a.py": b"x = 1\n" * 1000})
    archive.write_bytes(archive.read_bytes()[:-40])
    with pytest.raises(ArchiveRejected):
        inspect_archive(archive)


def test_rejects_over_50mb_extracted(tmp_path, monkeypatch):
    """ATC-77."""
    monkeypatch.setattr("app.persistence.filesystem.archives.get_settings", lambda: _small_limit())
    archive = make_zip(tmp_path / "a.zip", {"a.py": b"0" * 2000})  # compresses well (zip bomb)
    assert archive.stat().st_size < 1000
    with pytest.raises(ArchiveRejected, match="when extracted"):
        inspect_archive(archive)


def test_rejects_more_than_500_python_files(tmp_path, monkeypatch):
    """ATC-80."""
    archive = make_zip(tmp_path / "a.zip", {f"m{i}.py": b"" for i in range(501)})
    with pytest.raises(ArchiveRejected, match="501 Python files"):
        inspect_archive(archive)


def test_accepts_exactly_500_python_files(tmp_path):
    """ATC-79."""
    files = {f"m{i}.py": b"" for i in range(500)}
    assert inspect_archive(make_zip(tmp_path / "a.zip", files)).python_file_count == 500


def test_rejects_archive_without_python(tmp_path):
    """ATC-78."""
    archive = make_zip(tmp_path / "a.zip", {"README.md": b"hi"})
    with pytest.raises(ArchiveRejected, match="no Python files"):
        inspect_archive(archive)


def test_rejects_an_empty_archive(tmp_path):
    archive = make_zip(tmp_path / "a.zip", {})
    with pytest.raises(ArchiveRejected, match="no Python files"):
        inspect_archive(archive)


def test_only_directories_is_rejected(tmp_path):
    path = tmp_path / "a.zip"
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("pkg/", b"")
        zf.writestr("pkg/sub/", b"")
    with pytest.raises(ArchiveRejected, match="no Python files"):
        inspect_archive(path)


@pytest.mark.parametrize("name", ["../evil.py", "/abs/evil.py", "a/../../evil.py", "C:/evil.py"])
def test_rejects_path_traversal(tmp_path, name):
    """ATC-75."""
    archive = make_zip(tmp_path / "a.zip", {"ok.py": b"", name: b"x"})
    with pytest.raises(ArchiveRejected, match="unsafe file paths"):
        inspect_archive(archive)


def test_safe_extract_refuses_traversal(tmp_path):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("../escape.py", b"x")
    archive = tmp_path / "a.zip"
    archive.write_bytes(buf.getvalue())
    with pytest.raises(ArchiveRejected):
        safe_extract(archive, tmp_path / "out")
    assert not (tmp_path / "escape.py").exists()


# ---- Defensive checks: ours, not named by the SRS


def test_rejects_symlinks(tmp_path):
    """ATC-76."""
    archive = make_zip(tmp_path / "a.zip", {"ok.py": b""}, symlink="link.py")
    with pytest.raises(ArchiveRejected, match="links"):
        inspect_archive(archive)


def test_rejects_device_entries(tmp_path):
    archive = tmp_path / "r.zip"
    with zipfile.ZipFile(archive, "w") as zf:
        zf.writestr("app/a.py", b"x = 1\n")
        info = zipfile.ZipInfo("app/dev")
        info.external_attr = (stat.S_IFCHR | 0o644) << 16
        zf.writestr(info, b"")
    with pytest.raises(ArchiveRejected, match="links"):
        inspect_archive(archive)


def test_rejects_encrypted_entries(tmp_path):
    archive = tmp_path / "r.zip"
    make_zip(archive, {"app/a.py": b"x = 1\n"})
    data = bytearray(archive.read_bytes())
    # Set the "encrypted" flag in both the local and the central header.
    for sig in (b"PK\x03\x04", b"PK\x01\x02"):
        i = data.find(sig)
        offset = 6 if sig == b"PK\x03\x04" else 8
        data[i + offset] |= 0x1
    archive.write_bytes(bytes(data))
    with pytest.raises(ArchiveRejected):
        inspect_archive(archive)


@pytest.mark.parametrize("name", ["..\\evil.py", "app\\..\\..\\evil.py", "\\\\server\\x.py"])
def test_rejects_traversal_with_backslashes(tmp_path, name):
    archive = make_zip(tmp_path / "r.zip", {"app/a.py": b"x = 1\n", name: b"x"})
    with pytest.raises(ArchiveRejected, match="unsafe file paths"):
        inspect_archive(archive)


def test_header_that_understates_the_size_is_caught(tmp_path):
    """A zip bomb can claim a small size; the real data is decompressed and checked."""
    archive = tmp_path / "r.zip"
    make_zip(archive, {"app/a.py": b"x = 1\n" * 1000})
    data = bytearray(archive.read_bytes())
    central = data.find(b"PK\x01\x02")
    data[central + 24 : central + 28] = (10).to_bytes(4, "little")  # uncompressed size
    local = data.find(b"PK\x03\x04")
    data[local + 22 : local + 26] = (10).to_bytes(4, "little")
    archive.write_bytes(bytes(data))
    with pytest.raises(ArchiveRejected):
        inspect_archive(archive)


class _limits:
    def __init__(self, **overrides):
        self.upload_max_bytes = 50 * 1024 * 1024
        self.upload_max_python_files = 500
        self.upload_max_entries = 20000
        self.__dict__.update(overrides)


def test_rejects_more_than_20000_entries(tmp_path, monkeypatch):
    """Defensive entry-count limit; FR3.17's 500 counts Python files only."""
    monkeypatch.setattr(
        "app.persistence.filesystem.archives.get_settings", lambda: _limits(upload_max_entries=5)
    )
    files = {"a.py": b"x = 1\n", **{f"docs/n{i}.txt": b"" for i in range(5)}}
    archive = make_zip(tmp_path / "a.zip", files)
    with pytest.raises(ArchiveRejected, match="too many files"):
        inspect_archive(archive)


def test_rejects_compressed_archive_over_the_upload_cap(tmp_path, monkeypatch):
    """Defensive cap on the uploaded (compressed) file, the SDS archive_size_bytes limit.
    It is checked before the archive is opened, so the message is not the extracted one."""
    archive = make_zip(tmp_path / "a.zip", {"a.py": bytes(range(256)) * 20})
    size = archive.stat().st_size
    monkeypatch.setattr(
        "app.persistence.filesystem.archives.get_settings",
        lambda: _limits(upload_max_bytes=size - 1),
    )
    with pytest.raises(ArchiveRejected, match=r"^This archive is larger than 50 MB\.$"):
        inspect_archive(archive)


# ---- Accepted archives, extraction and discovery


def test_accepts_a_normal_repository(tmp_path):
    """ATC-73."""
    archive = make_zip(tmp_path / "a.zip", {"pkg/__init__.py": b"", "pkg/app.py": b"x = 1\n"})
    info = inspect_archive(archive)
    assert info.python_file_count == 2
    assert info.extracted_size_bytes == 6


def test_accepts_python_files_that_do_not_parse(tmp_path):
    """Archive rules only; a file with a syntax error is reported later by the analysers."""
    files = {"app/good.py": b"x = 1\n", "app/broken.py": b"def broken(:\n", "notes.txt": b"hi"}
    info = inspect_archive(make_zip(tmp_path / "a.zip", files))
    assert info.python_file_count == 2


def test_safe_extract_writes_files_inside_target(tmp_path):
    archive = make_zip(tmp_path / "a.zip", {"pkg/app.py": b"x = 1\n"})
    dest = tmp_path / "out"
    safe_extract(archive, dest)
    extracted = dest / "pkg" / "app.py"
    assert extracted.read_bytes() == b"x = 1\n"
    assert not extracted.stat().st_mode & 0o111  # not executable


def test_collect_targets_never_follows_symlinks(tmp_path):
    """SEC-7: discovery stays inside the workspace. A symlinked folder or file (which
    safe_extract never creates, but a workspace could hold) is neither entered nor listed."""
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.py").write_text("X = 1\n")
    root = tmp_path / "repo"
    (root / "app").mkdir(parents=True)
    (root / "app" / "a.py").write_text("X = 1\n")
    (root / "linked").symlink_to(outside, target_is_directory=True)
    (root / "app" / "link.py").symlink_to(outside / "secret.py")
    selection = select_targets(root, [])
    assert selection.target_files == ["app/a.py"]
    assert selection.extracted_size == len("X = 1\n")
