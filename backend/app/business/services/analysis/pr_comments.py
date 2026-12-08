"""Posting a diff-aware scan's findings to its Pull Request (FR5.22, FR6.13).

Only Open findings reported by this scan are posted, each once per Pull Request. Findings on
lines the PR added become inline review comments; the rest are listed in the review body.
Posting never fails the scan: problems are counted and shown as a warning.
"""

import logging

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.business.rules.catalogue import RULES_BY_ID, SEVERITIES
from app.persistence.database.models import Finding, PrComment, Project, Scan, ScanFinding
from app.persistence.github import client as github
from app.persistence.repositories import github_connections

log = logging.getLogger(__name__)

MAX_INLINE = 50
MAX_LISTED = 30


def _comment(f: Finding, severity: str) -> str:
    rule = RULES_BY_ID.get(f.rule_id)
    name = rule.name if rule else f.rule_id
    sources = ", ".join(f.analysers)
    return (
        f"**{severity} · {f.rule_id} {name}**\n\n{f.message}\n\n"
        f"<sub>Reported by CodeAudit ({sources}). Ignore it in CodeAudit to stop seeing it.</sub>"
    )


def post(
    db: Session, project: Project, scan: Scan, changed: dict[str, github.ChangedFile]
) -> tuple[int, int]:
    """Returns (comments posted, comments that could not be posted)."""
    rows = db.execute(
        select(Finding, ScanFinding.severity)
        .join(ScanFinding, ScanFinding.finding_id == Finding.id)
        .where(ScanFinding.scan_id == scan.id, Finding.status == "OPEN")
    ).all()
    already = set(
        db.scalars(
            select(PrComment.finding_id).where(
                PrComment.project_id == project.id, PrComment.pr_number == scan.pr_number
            )
        ).all()
    )
    rank = {s: i for i, s in enumerate(SEVERITIES)}
    todo = sorted(
        ((f, sev) for f, sev in rows if f.id not in already and f.file_path in changed),
        key=lambda x: (rank.get(x[1], 9), x[0].file_path, x[0].line_start or 0),
    )
    if not todo:
        return 0, 0

    inline, listed = [], []
    for f, sev in todo:
        lines = changed[f.file_path].added_lines
        if f.line_start and f.line_start in lines and len(inline) < MAX_INLINE:
            inline.append(
                (
                    f,
                    {
                        "path": f.file_path,
                        "line": f.line_start,
                        "side": "RIGHT",
                        "body": _comment(f, sev),
                    },
                )
            )
        else:
            listed.append((f, sev))

    counts = {s: sum(1 for _, sev in todo if sev == s) for s in SEVERITIES}
    summary = ", ".join(f"{n} {s.lower()}" for s, n in counts.items() if n)
    body = [
        f"### CodeAudit scan #{scan.scan_number}",
        f"{len(todo)} new findings in changed files ({summary}).",
    ]
    if listed:
        body.append("")
        for f, sev in listed[:MAX_LISTED]:
            where = f"{f.file_path}:{f.line_start}" if f.line_start else f.file_path
            body.append(f"- **{sev}** `{f.rule_id}` `{where}`: {f.message}")
        if len(listed) > MAX_LISTED:
            body.append(f"- …and {len(listed) - MAX_LISTED} more. See the scan in CodeAudit.")

    conn = github_connections.for_user(db, project.user_id)
    if conn is None or conn.status != "CONNECTED":
        return 0, len(todo)
    try:
        github.post_review(
            conn.installation_id,
            project.github_repo_full_name or "",
            scan.pr_number or 0,
            scan.head_revision or "",
            "\n".join(body),
            [c for _, c in inline],
        )
    except Exception:  # noqa: BLE001  never let GitHub fail a finished scan
        log.exception("Posting PR comments for scan %s failed", scan.id)
        return 0, len(todo)
    for f, _ in todo:
        db.add(
            PrComment(
                project_id=project.id, pr_number=scan.pr_number, finding_id=f.id, scan_id=scan.id
            )
        )
    db.commit()
    return len(todo), 0
