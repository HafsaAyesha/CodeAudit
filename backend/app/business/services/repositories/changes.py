"""The change set of a diff-aware scan (Module 6, FR10.5; Table 2.20, Revision Comparison
Requested): added, modified, deleted and renamed files between the base and head revisions,
for GitHub projects only, with excluded files dropped."""

from app.business.entities import Project
from app.business.services.analysis.exclusions import is_excluded
from app.business.services.analysis.snapshot import SnapshotError
from app.business.transactions import UnitOfWork
from app.persistence.github import client as github
from app.persistence.repositories import github_connections

ChangedFile = github.ChangedFile
GITHUB_COMPARE_FILE_LIMIT = github.GITHUB_COMPARE_FILE_LIMIT  # GitHub's limit, not the SRS's

TOO_MANY = (
    "Too many changed files for a diff-aware scan: GitHub reports at most "
    f"{GITHUB_COMPARE_FILE_LIMIT}. Run a full scan."
)


def _kept(change: ChangedFile, exclusions: list[str]) -> bool:
    """A rename is dropped only when both its paths are excluded: an included old path must
    still leave the index, and an included new path must enter it. Any other change is
    dropped when its path is excluded."""
    if change.status == "renamed" and change.previous_path is not None:
        return not (
            is_excluded(change.previous_path, exclusions) and is_excluded(change.path, exclusions)
        )
    return not is_excluded(change.path, exclusions)


def changed_files(
    uow: UnitOfWork, project: Project, base: str, head: str, exclusions: list[str]
) -> list[ChangedFile]:
    """Every change between `base` and `head` (all file types, removed files included, the
    old path of each rename in `previous_path`), after exclusions.

    "Keep" means M6 returns the record in the change set. It does not mean "analyse". M6
    decides what is in the change set; M7 alone decides analysis targets. For example, a
    rename whose new path is excluded is returned so M5 can drop the old entry, but M7 never
    analyses the new path.

    Raises SnapshotError, with the messages the scan stores as its failure reason, when the
    connection isn't usable, GitHub fails, or GitHub's 300-file limit may have cut the list
    (never a partial list, never a switch to a full scan)."""
    conn = github_connections.for_user(uow, project.user_id)
    if conn is None or conn.status != "CONNECTED":
        raise SnapshotError("GitHub authorization required.")
    try:
        files, possibly_truncated = github.compare(
            conn.installation_id, project.github_repo_full_name or "", base, head
        )
    except github.GitHubError as exc:
        if exc.auth_failed:
            conn.status = "INVALID"
            github_connections.save(uow, conn)
            uow.commit()
        raise SnapshotError(f"GitHub error: {exc}") from exc
    if possibly_truncated:
        raise SnapshotError(TOO_MANY)
    return [f for f in files if _kept(f, exclusions)]
