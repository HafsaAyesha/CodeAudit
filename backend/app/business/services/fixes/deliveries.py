"""Delivering approved fixes as a Pull Request or a patch (FR9.14 to FR9.19, FR18.6, FR18.7)."""

import re
from collections import defaultdict
from collections.abc import Callable
from pathlib import Path

from app.business.entities import Delivery, FixSuggestion, GitHubConnection, Project, Scan
from app.business.exceptions import BusinessError, ErrorKind
from app.business.rules.catalogue import RULES_BY_ID
from app.business.services.findings.findings import resolve_scan
from app.business.services.fixes.apply import ApplyError, FileChange, apply_to_file
from app.business.services.fixes.fixes import is_current
from app.business.services.profile.accounts import hold_account_work_lock
from app.business.services.repositories import github_connections as github_connections_service
from app.business.transactions import UnitOfWork
from app.persistence.filesystem import archives
from app.persistence.filesystem import workspace as fs
from app.persistence.github import client as github
from app.persistence.repositories import deliveries as deliveries_repo
from app.persistence.repositories import findings as findings_repo
from app.persistence.repositories import fixes as fixes_repo
from app.persistence.repositories import github_connections
from app.persistence.repositories import local_repositories as local_repos
from app.persistence.repositories import projects as projects_repo
from app.persistence.repositories import scans as scans_repo
from app.persistence.storage.file_store import get_store

_BRANCH = re.compile(
    r"^(?!/)(?!.*//)(?!.*\.\.)(?!.*@\{)(?!.*\.lock$)[A-Za-z0-9._/-]{1,200}(?<![./])$"
)


def approved_fixes(uow: UnitOfWork, project: Project) -> tuple[Scan, list[FixSuggestion]]:
    scan = resolve_scan(uow, project, None)
    return scan, fixes_repo.approved_undelivered(uow, project.id, scan.id)


def _require(uow: UnitOfWork, project: Project) -> tuple[Scan, list[FixSuggestion]]:
    scan, fixes = approved_fixes(uow, project)
    if not fixes:
        raise BusinessError(
            ErrorKind.INVALID, "validation_error", "Approve at least one passed fix first."
        )
    if not is_current(uow, project, scan):
        raise BusinessError(
            ErrorKind.CONFLICT, "scan_outdated", "A new version was uploaded. Scan it again."
        )
    return scan, fixes


def _changes(fixes: list[FixSuggestion], read: Callable[[str], str]) -> list[FileChange]:
    by_file: dict[str, list[tuple[int, dict]]] = defaultdict(list)
    for s in fixes:
        by_file[s.edit["file"]].append((s.id, s.edit))
    out = []
    for path in sorted(by_file):
        try:
            out.append(apply_to_file(path, read(path), by_file[path]))
        except ApplyError as exc:
            raise BusinessError(ErrorKind.CONFLICT, "apply_failed", f"{path}: {exc}") from exc
    return out


def _counts(diff: str) -> tuple[int, int]:
    added = sum(1 for ln in diff.splitlines() if ln.startswith("+") and not ln.startswith("+++"))
    removed = sum(1 for ln in diff.splitlines() if ln.startswith("-") and not ln.startswith("---"))
    return added, removed


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:40] or "fixes"


def _rule_name(uow: UnitOfWork, s: FixSuggestion) -> str:
    f = findings_repo.get(uow, s.finding_id)
    return RULES_BY_ID[f.rule_id].name if f and f.rule_id in RULES_BY_ID else "finding"


def summary(uow: UnitOfWork, project: Project) -> dict:
    """FR9.14: the approved fixes, the files they change and suggested branch and title."""
    scan, fixes = approved_fixes(uow, project)
    files: dict[str, dict] = {}
    for s in fixes:
        added, removed = _counts(s.diff or "")
        entry = files.setdefault(s.edit["file"], {"file": s.edit["file"], "added": 0, "removed": 0})
        entry["added"] += added
        entry["removed"] += removed
    out = {
        "type": "PULL_REQUEST" if project.source_type == "GITHUB" else "PATCH",
        "scan_number": scan.scan_number,
        "revision": scan.head_revision,
        "fix_ids": [s.id for s in fixes],
        "files": list(files.values()),
    }
    if fixes and project.source_type == "GITHUB":
        name = _rule_name(uow, fixes[0])
        first_file = Path(fixes[0].edit["file"]).name
        out["branch_name"] = f"codeaudit/fix-scan-{scan.scan_number}-{_slug(name)}"
        out["target_branch"] = project.branch
        out["pr_title"] = (
            f"CodeAudit: fix {name[0].lower() + name[1:]} in {first_file}"
            if len(fixes) == 1
            else f"CodeAudit: {len(fixes)} fixes from scan #{scan.scan_number}"
        )
    if project.source_type == "LOCAL":
        out["file_name"] = _patch_name(project, scan)
    return out


def _patch_name(project: Project, scan: Scan) -> str:
    return f"{_slug(project.name)}_scan-{scan.scan_number}_fixes.patch"


def _connection(uow: UnitOfWork, project: Project) -> GitHubConnection:
    conn = github_connections.for_user(uow, project.user_id)
    if conn is None or conn.status != "CONNECTED":
        raise BusinessError(
            ErrorKind.CONFLICT, "github_not_connected", "Reconnect GitHub to create Pull Requests."
        )
    return conn


def _github_error(
    uow: UnitOfWork, conn: GitHubConnection, exc: github.GitHubError
) -> BusinessError:
    github_connections_service.mark_invalid_on_auth_failure(uow, conn, exc)
    if isinstance(exc, github.RepositoryNotAccessible):
        return github_connections_service.api_error(exc)
    return BusinessError(ErrorKind.UPSTREAM_ERROR, "github_error", str(exc))


def check_branch(uow: UnitOfWork, project: Project, name: str) -> bool:
    if project.source_type != "GITHUB":
        raise BusinessError(
            ErrorKind.INVALID, "validation_error", "Only GitHub projects create Pull Requests."
        )
    if not _BRANCH.match(name):
        raise BusinessError(ErrorKind.INVALID, "validation_error", "Enter a valid branch name.")
    conn = _connection(uow, project)
    try:
        repo = github.ensure_repository(
            conn.installation_id, project.github_repo_full_name or "", project.github_repo_id
        )
        return github.branch_exists(conn.installation_id, repo.full_name, name)
    except github.GitHubError as exc:
        raise _github_error(uow, conn, exc) from exc


def create_pull_request(uow: UnitOfWork, project: Project, branch: str, title: str) -> Delivery:
    """FR9.16: a new branch from the scanned commit. E9.16: on error the fixes stay approved."""
    branch, title = branch.strip(), title.strip()
    if project.source_type != "GITHUB":
        raise BusinessError(
            ErrorKind.INVALID, "validation_error", "Only GitHub projects create Pull Requests."
        )
    if not _BRANCH.match(branch):
        raise BusinessError(
            ErrorKind.INVALID,
            "validation_error",
            "Enter a valid branch name.",
            fields={"branch_name": "Enter a valid branch name."},
        )
    if not title or len(title) > 255:
        raise BusinessError(
            ErrorKind.INVALID,
            "validation_error",
            "Enter a title.",
            fields={"pr_title": "Enter a title (at most 255 characters)."},
        )
    # FR3.6: account deletion waits for this; if it won the race, the project is gone.
    hold_account_work_lock(uow, project.user_id)
    if projects_repo.get(uow, project.id) is None:
        raise BusinessError(ErrorKind.NOT_FOUND, "not_found", "Project not found.")
    scan, fixes = _require(uow, project)
    conn = _connection(uow, project)
    sha = scan.head_revision or ""
    try:
        repo = github.ensure_repository(
            conn.installation_id, project.github_repo_full_name or "", project.github_repo_id
        ).full_name
        if github.branch_exists(conn.installation_id, repo, branch):
            raise BusinessError(
                ErrorKind.CONFLICT,
                "branch_exists",
                "Branch already exists.",
                fields={"branch_name": "Branch already exists."},
            )
        changes = _changes(fixes, lambda p: github.file_at(conn.installation_id, repo, p, sha))
        lines = []
        for s in fixes:
            f = findings_repo.get(uow, s.finding_id)
            if f:
                where = f"{f.file_path}:{f.line_start or ''}"
                lines.append(
                    f"- `{f.rule_id}` {_rule_name(uow, s)} in `{where}`: "
                    f"{(s.explanation or '').strip()}"
                )
        body = (
            f"Fixes suggested by {fixes[0].provider.title()} and approved in CodeAudit after "
            f"re-checking them with CodeAudit's analysers (scan #{scan.scan_number}, commit "
            f"{sha[:7]}).\n\n" + "\n".join(lines) + "\n\nPassing CodeAudit's checks does not prove "
            "a fix is functionally correct. Please review and test before merging."
        )
        created = github.create_fix_pull_request(
            conn.installation_id,
            repo,
            sha,
            project.branch or "",
            branch,
            title,
            body,
            {c.path: c.after for c in changes},
            title,
        )
    except github.GitHubError as exc:
        if exc.status == 422 and str(exc) == "Branch already exists.":
            raise BusinessError(
                ErrorKind.CONFLICT,
                "branch_exists",
                "Branch already exists.",
                fields={"branch_name": "Branch already exists."},
            ) from exc
        # Read before _github_error wraps it. Set only when the branch is provably ours (the
        # ref POST succeeded, or GitHub showed it points at our new commit). CodeAudit never
        # deletes a branch in the user's repository, so it says what is left behind.
        leftover = exc.branch_created
        error = _github_error(uow, conn, exc)
        if leftover:
            error.message = (
                f"{error.message} The branch {branch} was created on GitHub. Delete it there or "
                "choose another branch name before trying again."
            )
        raise error from exc
    return _deliver(
        uow,
        fixes,
        Delivery(
            project_id=project.id,
            type="PULL_REQUEST",
            branch_name=branch,
            pr_title=title,
            pr_number=created.number,
            pr_url=created.url,
        ),
    )


def _deliver(uow: UnitOfWork, fixes: list[FixSuggestion], delivery: Delivery) -> Delivery:
    deliveries_repo.add(uow, delivery)
    for s in fixes:
        s.delivery_id = delivery.id
        fixes_repo.save(uow, s)
    uow.commit()
    return delivery


def _local_texts(uow: UnitOfWork, project: Project, paths: set[str]) -> dict[str, str]:
    repo = local_repos.get(uow, project.local_repository_id)
    if repo is None or not repo.archive_path:
        raise BusinessError(
            ErrorKind.CONFLICT, "archive_missing", "The local repository archive is missing."
        )
    with fs.temporary_directory("codeaudit-patch-") as tmp:
        archive = tmp / "source.zip"
        get_store(uow).get_to(repo.archive_path, archive)
        return archives.read_text_entries(archive, paths)


def create_patch(uow: UnitOfWork, project: Project) -> Delivery:
    """FR9.18: a unified diff against the scanned version, applied with `git apply`."""
    if project.source_type != "LOCAL":
        raise BusinessError(
            ErrorKind.INVALID, "validation_error", "Only local projects download patches."
        )
    scan, fixes = _require(uow, project)
    texts = _local_texts(uow, project, {s.edit["file"] for s in fixes})

    def read(path: str) -> str:
        if path not in texts:
            raise BusinessError(
                ErrorKind.CONFLICT, "apply_failed", f"{path} is not in the scanned version."
            )
        return texts[path]

    changes = _changes(fixes, read)
    patch = "".join(c.diff for c in changes)
    return _deliver(uow, fixes, Delivery(project_id=project.id, type="PATCH", patch=patch))


def owned_delivery(uow: UnitOfWork, project: Project, delivery_id: int) -> Delivery:
    d = deliveries_repo.get(uow, delivery_id)
    if d is None or d.project_id != project.id:
        raise BusinessError(ErrorKind.NOT_FOUND, "not_found", "Delivery not found.")
    return d


def patch_file_name(uow: UnitOfWork, project: Project, d: Delivery) -> str:
    delivered = fixes_repo.delivered_in(uow, d.id)
    scan = scans_repo.get(uow, delivered[0].scan_id) if delivered else None
    return _patch_name(project, scan) if scan else f"{_slug(project.name)}_fixes.patch"


def delivery_out(uow: UnitOfWork, d: Delivery) -> dict:
    return {
        "id": d.id,
        "type": d.type,
        "branch_name": d.branch_name,
        "pr_title": d.pr_title,
        "pr_number": d.pr_number,
        "pr_url": d.pr_url,
        "created_at": d.created_at,
        "fix_ids": [s.id for s in fixes_repo.delivered_in(uow, d.id)],
    }


def latest_delivery(uow: UnitOfWork, project: Project) -> Delivery | None:
    return deliveries_repo.latest(uow, project.id)
