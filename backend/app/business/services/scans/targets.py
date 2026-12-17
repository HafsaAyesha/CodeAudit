"""Scan target selection (Module 7, FR12.3): exclusions and the post-exclusion limits.

Runs right after Module 6 has prepared the snapshot (``snapshot.prepare``). Files are only
listed, never read or executed.
"""

from dataclasses import dataclass
from pathlib import Path

from app.business.services.analysis.exclusions import is_excluded
from app.business.services.analysis.snapshot import SnapshotError
from app.core.config import get_settings
from app.persistence.filesystem import workspace as fs


@dataclass(frozen=True)
class TargetSelection:
    target_files: list[str]  # Python files after exclusions, sorted
    extracted_size: int  # bytes of every non-excluded file
    python_file_count: int


def select_targets(root: Path, exclusions: list[str]) -> TargetSelection:
    """The Python files to analyse after exclusions; SnapshotError if FR12.3 is broken."""
    settings = get_settings()
    files = fs.walk_files(
        root,
        keep_dir=lambda rel: not is_excluded(rel, exclusions),
        keep_file=lambda rel: not is_excluded(rel, exclusions),
    )
    targets = [rel for rel, _ in files if rel.endswith(".py")]
    total = sum(size for _, size in files)
    if total > settings.upload_max_bytes:
        raise SnapshotError("The repository is larger than 50 MB after exclusions.")
    if len(targets) > settings.upload_max_python_files:
        raise SnapshotError(
            f"The repository has {len(targets)} Python files after exclusions; "
            f"the limit is {settings.upload_max_python_files}."
        )
    if not targets:
        raise SnapshotError("No Python files to analyse after exclusions.")
    return TargetSelection(targets, total, len(targets))
