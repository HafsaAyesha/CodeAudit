"""Exclusion matching (FR5.19, FR5.21).

A pattern without "/" or glob characters (e.g. "venv") excludes every file or directory with
that name at any depth. Any other pattern is matched against the repository-relative path and
its parent directories, so "migrations/" and "tests/fixtures/**" both work.
"""

from fnmatch import fnmatchcase
from pathlib import PurePosixPath

GLOB_CHARS = set("*?[")


def is_excluded(rel_path: str, patterns: list[str]) -> bool:
    path = PurePosixPath(rel_path)
    parts = path.parts
    parents = ["/".join(parts[: i + 1]) for i in range(len(parts))]
    for raw in patterns:
        pattern = raw.strip().strip("/")
        if not pattern:
            continue
        if "/" not in pattern and not (GLOB_CHARS & set(pattern)):
            if pattern in parts:
                return True
            continue
        if pattern.endswith("/**"):
            base = pattern[:-3]
            if any(fnmatchcase(p, base) for p in parents[:-1]):
                return True
        if any(fnmatchcase(p, pattern) for p in parents):
            return True
        if "/" not in pattern and any(fnmatchcase(part, pattern) for part in parts):
            return True
    return False
