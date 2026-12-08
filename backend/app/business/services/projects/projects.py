"""Project helpers: ownership, defaults and active-work checks."""

import tempfile
import zipfile
from pathlib import Path, PurePosixPath

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.business.exceptions import BusinessError, ErrorKind
from app.business.rules.catalogue import ANALYSERS, DEFAULT_EXCLUSIONS, DEFAULT_THRESHOLDS
from app.persistence.database.models import LocalRepository, Project, ProjectConfiguration, User
from app.persistence.storage.file_store import get_store


def owned_project(db: Session, user: User, project_id: int) -> Project:
    """Load a project only if it belongs to the user (SEC-1). Others get a plain 404."""
    project = db.scalar(
        select(Project)
        .where(Project.id == project_id, Project.user_id == user.id)
        .options(selectinload(Project.configuration), selectinload(Project.layers))
    )
    if project is None:
        raise BusinessError(ErrorKind.NOT_FOUND, "not_found", "Project not found.")
    return project


def default_configuration() -> ProjectConfiguration:
    """FR4.12 / FR5.21: every analyser and rule on, default thresholds and exclusions.
    Layer checks stay off until a layer is mapped."""
    return ProjectConfiguration(
        enabled_analysers=list(ANALYSERS),
        rule_settings={},
        thresholds=dict(DEFAULT_THRESHOLDS),
        exclusions=list(DEFAULT_EXCLUSIONS),
        pr_comments_enabled=False,
    )


def project_has_active_work(db: Session, project: Project) -> bool:
    """FR4.6: a running scan, fix generation, validation or PR creation blocks deletion.

    PR creation runs inside its request, so it cannot be left running.
    """
    from sqlalchemy import select

    from app.business.services.fixes.validations import active_validation
    from app.business.services.scans.scans import active_scan
    from app.persistence.database.models import FixSuggestion

    if active_scan(db, project.id) is not None or active_validation(db, project.id) is not None:
        return True
    return (
        db.scalar(
            select(FixSuggestion.id).where(
                FixSuggestion.project_id == project.id, FixSuggestion.status == "GENERATING"
            )
        )
        is not None
    )


def local_folders(db: Session, repo: LocalRepository) -> list[str]:
    """Directory paths inside the latest uploaded archive, without extracting it."""
    if not repo.archive_path:
        return []
    with tempfile.TemporaryDirectory(prefix="codeaudit-tree-") as tmp:
        path = Path(tmp) / "archive.zip"
        get_store(db).get_to(repo.archive_path, path)
        with zipfile.ZipFile(path) as zf:
            names = zf.namelist()
    dirs: set[str] = set()
    for name in names:
        parts = PurePosixPath(name.replace("\\", "/")).parts
        # Every parent directory of every entry; a trailing "/" entry is itself a directory.
        upto = len(parts) if name.endswith("/") else len(parts) - 1
        for i in range(1, upto + 1):
            dirs.add("/".join(parts[:i]))
    return sorted(d for d in dirs if d and ".." not in d.split("/"))
