"""Repository snapshot preparation (Module 6 FE-2, FR10.3, FR10.4, FR12.3).

Every scan works on its own temporary copy of the repository, which is deleted when the job
ends. Files are only read, never executed.
"""

from dataclasses import dataclass
from pathlib import Path

from app.business.entities import Project
from app.business.services.analysis.exclusions import is_excluded
from app.business.transactions import UnitOfWork
from app.core.config import get_settings
from app.persistence.filesystem import workspace as fs
from app.persistence.filesystem.archives import ArchiveRejected, safe_extract
from app.persistence.github import client as github
from app.persistence.repositories import github_connections
from app.persistence.repositories import local_repositories as local_repos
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
        fs.remove_tree(self.workspace)


def collect_targets(root: Path, exclusions: list[str]) -> tuple[list[str], int]:
    """Python files after exclusions, and the total size of all non-excluded files."""
    files = fs.walk_files(
        root,
        keep_dir=lambda rel: not is_excluded(rel, exclusions),
        keep_file=lambda rel: not is_excluded(rel, exclusions),
    )
    targets = [rel for rel, _ in files if rel.endswith(".py")]
    return targets, sum(size for _, size in files)


def prepare(
    uow: UnitOfWork, project: Project, exclusions: list[str], ref: str | None = None
) -> Snapshot:
    settings = get_settings()
    workspace = fs.new_workspace("scan-")
    try:
        if project.source_type == "LOCAL":
            repo = local_repos.get(uow, project.local_repository_id)
            if repo is None or not repo.archive_path:
                raise SnapshotError("The local repository archive is missing.")
            archive = workspace / "source.zip"
            get_store(uow).get_to(repo.archive_path, archive)
            revision = f"v{repo.latest_version}"
            max_bytes = settings.upload_max_bytes
        else:
            conn = github_connections.for_user(uow, project.user_id)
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
                    github_connections.save(uow, conn)
                    uow.commit()
                raise SnapshotError(f"GitHub error: {exc}") from exc
            max_bytes = GITHUB_DOWNLOAD_LIMIT
        extract_to = workspace / "repo"
        try:
            safe_extract(archive, extract_to, max_bytes=max_bytes)
        except ArchiveRejected as exc:
            raise SnapshotError(str(exc)) from exc
        fs.delete_file(archive)
        root = fs.single_top_folder(extract_to) if project.source_type == "GITHUB" else extract_to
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
        fs.remove_tree(workspace)
        raise
