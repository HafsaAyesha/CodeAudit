"""Posting a diff-aware scan's findings to its Pull Request (FR5.22, FR6.13, FR17.8, FR17.9).

FR17.8: a finding is eligible when it is Open, reported by this scan, on a line the PR added
or changed (head side), and not already posted on this PR. Findings without a line, or on
unchanged lines, are not posted. Eligible findings become inline review comments, up to
MAX_INLINE; only the overflow is listed in the review body, up to MAX_LISTED. Both limits are
our implementation limits, not SRS requirements.

FR17.9: posting never fails the scan and never changes a finding status: problems are
counted and shown as a warning.

When GitHub sends no line-level diff for a changed file (a diff too large to show, or a pure
rename), its changed lines are unknown, so none of its findings is eligible. Those findings are
returned as skipped, so the scan can say why they were not posted (owner decision, 18 Dec 2026;
a UX note, not an FR17.9 failure).
"""

import logging

from app.business.entities import Finding, PrComment, Project, Scan
from app.business.rules.catalogue import RULES_BY_ID, SEVERITIES
from app.business.transactions import UnitOfWork
from app.persistence.github import client as github
from app.persistence.repositories import findings as findings_repo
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


def scan_marker(scan: Scan) -> str:
    """GitHub doesn't render HTML comments, so users don't see it."""
    return f"<!-- codeaudit-scan:{scan.id} -->"


def _on_changed_line(f: Finding, changed: dict[str, github.ChangedFile]) -> bool:
    """FR17.8: on a line the PR added or changed. A removed line has no head-side finding."""
    change = changed.get(f.file_path)
    return change is not None and bool(f.line_start) and f.line_start in change.added_lines


def _lines_unknown(f: Finding, changed: dict[str, github.ChangedFile]) -> bool:
    """In a changed file for which GitHub sent no line-level diff."""
    change = changed.get(f.file_path)
    return change is not None and not change.has_patch


def post(
    uow: UnitOfWork, project: Project, scan: Scan, changed: dict[str, github.ChangedFile]
) -> tuple[int, int, list[Finding]]:
    """Returns (comments posted, comments that could not be posted, findings skipped because
    GitHub sent no line-level diff for their file)."""
    rows = [(f, sev) for f, sev, _ in findings_repo.reported_by(uow, scan.id) if f.status == "OPEN"]
    already = findings_repo.posted_pr_comments(uow, project.id, scan.pr_number or 0)
    rank = {s: i for i, s in enumerate(SEVERITIES)}
    fresh = [(f, sev) for f, sev in rows if f.id not in already]
    skipped = [f for f, _ in fresh if _lines_unknown(f, changed)]
    todo = sorted(
        ((f, sev) for f, sev in fresh if _on_changed_line(f, changed)),
        key=lambda x: (rank.get(x[1], 9), x[0].file_path, x[0].line_start or 0),
    )
    if not todo:
        return 0, 0, skipped

    inline, listed = [], []
    for f, sev in todo:
        if len(inline) < MAX_INLINE:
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
        f"{len(todo)} new findings on changed lines ({summary}).",
    ]
    if listed:
        body.append("")
        for f, sev in listed[:MAX_LISTED]:
            where = f"{f.file_path}:{f.line_start}" if f.line_start else f.file_path
            body.append(f"- **{sev}** `{f.rule_id}` `{where}`: {f.message}")
        if len(listed) > MAX_LISTED:
            body.append(f"- …and {len(listed) - MAX_LISTED} more. See the scan in CodeAudit.")

    # One hidden line ties the review to this scan, so after an unclear GitHub failure the
    # client can tell our review from an older one with the same text (M6 Phase 5B).
    marker = scan_marker(scan)
    body += ["", marker]

    conn = github_connections.for_user(uow, project.user_id)
    if conn is None or conn.status != "CONNECTED":
        return 0, len(todo), skipped
    try:
        posted = github.post_review(
            conn.installation_id,
            project.github_repo_full_name or "",
            scan.pr_number or 0,
            scan.head_revision or "",
            "\n".join(body),
            [c for _, c in inline],
            marker=marker,
        )
    except Exception:  # noqa: BLE001  never let GitHub fail a finished scan
        log.exception("Posting PR comments for scan %s failed", scan.id)
        return 0, len(todo), skipped
    for f, comment_id, review_id in _github_ids(posted, [f for f, _ in inline], listed):
        findings_repo.add_pr_comment(
            uow,
            PrComment(
                project_id=project.id,
                pr_number=scan.pr_number,
                finding_id=f.id,
                scan_id=scan.id,
                github_comment_id=comment_id,
                github_review_id=review_id,
            ),
        )
    uow.commit()
    return len(todo), 0, skipped


def _github_ids(
    posted: github.PostedReview, inline: list[Finding], listed: list[tuple[Finding, str]]
) -> list[tuple[Finding, int | None, int | None]]:
    """(finding, github_comment_id, github_review_id) with exactly one id set (SDS 3.5.17).

    Inline findings get their own review comment's id; findings in the review body share the
    review's id. If GitHub rejected the inline positions, every finding went into one plain PR
    comment and shares that comment's id. An inline comment that could not be matched after
    posting is recorded against its review."""
    everything = inline + [f for f, _ in listed]
    if posted.issue_comment_id is not None:
        return [(f, posted.issue_comment_id, None) for f in everything]
    out = []
    for f, comment_id in zip(inline, posted.comment_ids or [None] * len(inline), strict=True):
        out.append((f, comment_id, None) if comment_id else (f, None, posted.review_id))
    out += [(f, None, posted.review_id) for f, _ in listed]
    return out
