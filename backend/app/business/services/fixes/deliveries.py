"""Delivering approved fixes as a Pull Request or a patch (FR9.14 to FR9.19, FR18.6, FR18.7)."""

import re
import tempfile
import zipfile
from collections import defaultdict
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.business.exceptions import BusinessError, ErrorKind
from app.business.rules.catalogue import RULES_BY_ID
from app.business.services.findings.findings import resolve_scan
from app.business.services.fixes.apply import ApplyError, FileChange, apply_to_file
from app.business.services.fixes.fixes import is_current
from app.business.services.profile.accounts import hold_account_work_lock
from app.persistence.database.models import (
    Delivery,
    Finding,
    FixSuggestion,
    GitHubConnection,
    LocalRepository,
    Project,
    Scan,
)
from app.persistence.github import client as github
from app.persistence.repositories import github_connections
from app.persistence.storage.file_store import get_store

_BRANCH = re.compile(
    r"^(?!/)(?!.*//)(?!.*\.\.)(?!.*@\{)(?!.*\.lock$)[A-Za-z0-9._/-]{1,200}(?<![./])$"
)


def approved_fixes(db: Session, project: Project) -> tuple[Scan, list[FixSuggestion]]:
    scan = resolve_scan(db, project, None)
    fixes = db.scalars(
        select(FixSuggestion)
        .where(
            FixSuggestion.project_id == project.id,
            FixSuggestion.scan_id == scan.id,
            FixSuggestion.approved.is_(True),
            FixSuggestion.delivery_id.is_(None),
            FixSuggestion.status == "READY",
        )
        .order_by(FixSuggestion.id)
    ).all()
    return scan, list(fixes)


def _require(db: Session, project: Project) -> tuple[Scan, list[FixSuggestion]]:
    scan, fixes = approved_fixes(db, project)
    if not fixes:
        raise BusinessError(
            ErrorKind.INVALID, "validation_error", "Approve at least one passed fix first."
        )
    if not is_current(db, project, scan):
        raise BusinessError(
            ErrorKind.CONFLICT, "scan_outdated", "A new version was uploaded. Scan it again."
        )
    return scan, fixes


def _changes(fixes: list[FixSuggestion], read) -> list[FileChange]:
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


def _rule_name(db: Session, s: FixSuggestion) -> str:
    f = db.get(Finding, s.finding_id)
    return RULES_BY_ID[f.rule_id].name if f and f.rule_id in RULES_BY_ID else "finding"


def summary(db: Session, project: Project) -> dict:
    """FR9.14: the approved fixes, the files they change and suggested branch and title."""
    scan, fixes = approved_fixes(db, project)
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
        name = _rule_name(db, fixes[0])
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


def _connection(db: Session, project: Project) -> GitHubConnection:
    conn = github_connections.for_user(db, project.user_id)
    if conn is None or conn.status != "CONNECTED":
        raise BusinessError(
            ErrorKind.CONFLICT, "github_not_connected", "Reconnect GitHub to create Pull Requests."
        )
    return conn


def _github_error(db: Session, conn: GitHubConnection, exc: github.GitHubError) -> BusinessError:
    if exc.auth_failed:
        conn.status = "INVALID"
        db.commit()
    if isinstance(exc, github.RepositoryNotAccessible):
        return github.api_error(exc)
    return BusinessError(ErrorKind.UPSTREAM_ERROR, "github_error", str(exc))


def check_branch(db: Session, project: Project, name: str) -> bool:
    if project.source_type != "GITHUB":
        raise BusinessError(
            ErrorKind.INVALID, "validation_error", "Only GitHub projects create Pull Requests."
        )
    if not _BRANCH.match(name):
        raise BusinessError(ErrorKind.INVALID, "validation_error", "Enter a valid branch name.")
    conn = _connection(db, project)
    try:
        repo = github.ensure_repository(
            conn.installation_id, project.github_repo_full_name or "", project.github_repo_id
        )
        return github.branch_exists(conn.installation_id, repo.full_name, name)
    except github.GitHubError as exc:
        raise _github_error(db, conn, exc) from exc


def create_pull_request(db: Session, project: Project, branch: str, title: str) -> Delivery:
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
    hold_account_work_lock(db, project.user_id)
    if db.scalar(select(Project.id).where(Project.id == project.id)) is None:
        raise BusinessError(ErrorKind.NOT_FOUND, "not_found", "Project not found.")
    scan, fixes = _require(db, project)
    conn = _connection(db, project)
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
            f = db.get(Finding, s.finding_id)
            if f:
                lines.append(
                    f"- `{f.rule_id}` {_rule_name(db, s)} in `{f.file_path}:{f.line_start or ''}`: "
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
        raise _github_error(db, conn, exc) from exc
    delivery = Delivery(
        project_id=project.id,
        type="PULL_REQUEST",
        branch_name=branch,
        pr_title=title,
        pr_number=created.number,
        pr_url=created.url,
    )
    db.add(delivery)
    db.flush()
    for s in fixes:
        s.delivery_id = delivery.id
    db.commit()
    return delivery


def _local_reader(db: Session, project: Project, workdir: Path):
    repo = db.get(LocalRepository, project.local_repository_id)
    if repo is None or not repo.archive_path:
        raise BusinessError(
            ErrorKind.CONFLICT, "archive_missing", "The local repository archive is missing."
        )
    archive = workdir / "source.zip"
    get_store(db).get_to(repo.archive_path, archive)
    zf = zipfile.ZipFile(archive)
    names = {n.replace("\\", "/").removeprefix("./"): n for n in zf.namelist()}

    def read(path: str) -> str:
        name = names.get(path)
        if name is None:
            raise BusinessError(
                ErrorKind.CONFLICT, "apply_failed", f"{path} is not in the scanned version."
            )
        return zf.read(name).decode("utf-8-sig")

    return read


def create_patch(db: Session, project: Project) -> Delivery:
    """FR9.18: a unified diff against the scanned version, applied with `git apply`."""
    if project.source_type != "LOCAL":
        raise BusinessError(
            ErrorKind.INVALID, "validation_error", "Only local projects download patches."
        )
    scan, fixes = _require(db, project)
    with tempfile.TemporaryDirectory(prefix="codeaudit-patch-") as tmp:
        changes = _changes(fixes, _local_reader(db, project, Path(tmp)))
    patch = "".join(c.diff for c in changes)
    delivery = Delivery(project_id=project.id, type="PATCH", patch=patch)
    db.add(delivery)
    db.flush()
    for s in fixes:
        s.delivery_id = delivery.id
    db.commit()
    return delivery


def owned_delivery(db: Session, project: Project, delivery_id: int) -> Delivery:
    d = db.get(Delivery, delivery_id)
    if d is None or d.project_id != project.id:
        raise BusinessError(ErrorKind.NOT_FOUND, "not_found", "Delivery not found.")
    return d


def patch_file_name(db: Session, project: Project, d: Delivery) -> str:
    s = db.scalar(select(FixSuggestion).where(FixSuggestion.delivery_id == d.id))
    scan = db.get(Scan, s.scan_id) if s else None
    return _patch_name(project, scan) if scan else f"{_slug(project.name)}_fixes.patch"


def delivery_out(db: Session, d: Delivery) -> dict:
    fixes = db.scalars(select(FixSuggestion.id).where(FixSuggestion.delivery_id == d.id)).all()
    return {
        "id": d.id,
        "type": d.type,
        "branch_name": d.branch_name,
        "pr_title": d.pr_title,
        "pr_number": d.pr_number,
        "pr_url": d.pr_url,
        "created_at": d.created_at,
        "fix_ids": list(fixes),
    }


def latest_delivery(db: Session, project: Project) -> Delivery | None:
    return db.scalar(
        select(Delivery).where(Delivery.project_id == project.id).order_by(Delivery.id.desc())
    )
