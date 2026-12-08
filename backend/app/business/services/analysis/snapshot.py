"""Repository snapshot preparation (Module 6 FE-2, FR10.3, FR10.4, FR12.3).

Every scan works on its own temporary copy of the repository, which is deleted when the job
ends. Files are only read, never executed.
"""

import os
import shutil
import tempfile
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy.orm import Session

from app.business.services.analysis.exclusions import is_excluded
from app.core.config import get_settings
from app.persistence.database.models import LocalRepository, Project
from app.persistence.filesystem.archives import ArchiveRejected, safe_extract
from app.persistence.github import client as github
from app.persistence.repositories import github_connections
from app.persistence.storage.file_store import get_store

# A GitHub download may be larger than the 50 MB analysed after exclusions (vendored
# dependencies, assets...). Cap the raw download separately.
GITHUB_DOWNLOAD_LIMIT = 200 * 1024 * 1024


class SnapshotError(Exception):
    """The snapshot cannot be prepared; the message becomes the scan's failure reason."""


@dataclass
class Snapshot:
    workspace: Path  # temporary folder, deleted by cleanup()
    root: Path  # repository root inside the workspace
    revision: str  # commit SHA or "v<N>"
    target_files: list[str]  # Python files after exclusions
    total_bytes: int

    def cleanup(self) -> None:
        shutil.rmtree(self.workspace, ignore_errors=True)


def _new_workspace() -> Path:
    base = Path(get_settings().workspace_dir)
    base.mkdir(parents=True, exist_ok=True)
    return Path(tempfile.mkdtemp(prefix="scan-", dir=base))


def _single_top_folder(path: Path) -> Path:
    entries = [p for p in path.iterdir()]
    if len(entries) == 1 and entries[0].is_dir():
        return entries[0]
    return path


def collect_targets(root: Path, exclusions: list[str]) -> tuple[list[str], int]:
    """Python files after exclusions, and the total size of all non-excluded files."""
    targets: list[str] = []
    total = 0
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        rel_dir = Path(dirpath).relative_to(root).as_posix()
        rel_dir = "" if rel_dir == "." else rel_dir
        # Prune excluded directories so their contents are never even listed.
        dirnames[:] = sorted(
            d
            for d in dirnames
            if not is_excluded(f"{rel_dir}/{d}" if rel_dir else d, exclusions)
            and not Path(dirpath, d).is_symlink()
        )
        for name in sorted(filenames):
            rel = f"{rel_dir}/{name}" if rel_dir else name
            full = Path(dirpath, name)
            if full.is_symlink() or is_excluded(rel, exclusions):
                continue
            total += full.stat().st_size
            if name.endswith(".py"):
                targets.append(rel)
    return targets, total


def prepare(
    db: Session, project: Project, exclusions: list[str], ref: str | None = None
) -> Snapshot:
    settings = get_settings()
    workspace = _new_workspace()
    try:
        if project.source_type == "LOCAL":
            repo = db.get(LocalRepository, project.local_repository_id)
            if repo is None or not repo.archive_path:
                raise SnapshotError("The local repository archive is missing.")
            archive = workspace / "source.zip"
            get_store(db).get_to(repo.archive_path, archive)
            revision = f"v{repo.latest_version}"
            max_bytes = settings.upload_max_bytes
        else:
            conn = github_connections.for_user(db, project.user_id)
            if conn is None or conn.status != "CONNECTED":
                raise SnapshotError("GitHub authorization required.")
            try:
                # FR3.11: access is checked again when the scan runs, not only when it starts.
                full_name = github.ensure_repository(
                    conn.installation_id,
                    project.github_repo_full_name or "",
                    project.github_repo_id,
                ).full_name
                revision = ref or github.branch_head(
                    conn.installation_id, full_name, project.branch or ""
                )
                archive = workspace / "source.zip"
                github.download_zipball(
                    conn.installation_id,
                    full_name,
                    revision,
                    archive,
                    GITHUB_DOWNLOAD_LIMIT,
                )
            except github.GitHubError as exc:
                if exc.auth_failed:
                    conn.status = "INVALID"
                    db.commit()
                raise SnapshotError(f"GitHub error: {exc}") from exc
            max_bytes = GITHUB_DOWNLOAD_LIMIT
        extract_to = workspace / "repo"
        try:
            safe_extract(archive, extract_to, max_bytes=max_bytes)
        except ArchiveRejected as exc:
            raise SnapshotError(str(exc)) from exc
        archive.unlink(missing_ok=True)
        root = _single_top_folder(extract_to) if project.source_type == "GITHUB" else extract_to
        targets, total = collect_targets(root, exclusions)
        if total > settings.upload_max_bytes:
            raise SnapshotError("The repository is larger than 50 MB after exclusions.")
        if len(targets) > settings.upload_max_python_files:
            raise SnapshotError(
                f"The repository has {len(targets)} Python files after exclusions; "
                f"the limit is {settings.upload_max_python_files}."
            )
        if not targets:
            raise SnapshotError("No Python files to analyse after exclusions.")
        return Snapshot(workspace, root, revision, targets, total)
    except BaseException:
        shutil.rmtree(workspace, ignore_errors=True)
        raise
