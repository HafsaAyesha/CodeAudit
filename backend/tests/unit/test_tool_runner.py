"""Persistence: the worker facts that the PER-5 benchmark records."""

from app.persistence.static_tools.runner import memory_limit_mb


def _file(tmp_path, name: str, text: str) -> str:
    path = tmp_path / name
    path.write_text(text)
    return str(path)


def test_memory_limit_is_read_from_cgroup_v2(tmp_path):
    v2 = _file(tmp_path, "memory.max", f"{4 * 1024**3}\n")
    assert memory_limit_mb((v2,)) == 4096


def test_unlimited_memory_gives_none(tmp_path):
    assert memory_limit_mb((_file(tmp_path, "memory.max", "max\n"),)) is None
    # cgroup v1 reports "no limit" as a huge number.
    assert memory_limit_mb((_file(tmp_path, "limit", "9223372036854771712\n"),)) is None


def test_cgroup_v1_is_used_when_v2_is_missing(tmp_path):
    v1 = _file(tmp_path, "memory.limit_in_bytes", f"{2 * 1024**3}")
    assert memory_limit_mb((str(tmp_path / "missing"), v1)) == 2048


def test_no_cgroup_file_gives_none(tmp_path):
    assert memory_limit_mb((str(tmp_path / "a"), str(tmp_path / "b"))) is None
