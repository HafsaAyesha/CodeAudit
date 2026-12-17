"""Worker maintenance (Module 6, Table 2.20 Workflow Ended).

A job's ``finally`` block deletes its workspace, but not when the worker process is killed.
When a worker starts, it deletes the workspaces such a worker left behind."""

import logging

from app.persistence.filesystem import workspace as fs

log = logging.getLogger(__name__)

# Our safeguard, not an SRS timeout: the 30-minute job limit (FR12.7) plus a 15-minute margin.
STALE_WORKSPACE_SECONDS = 45 * 60


def sweep_stale_workspaces() -> int:
    """Delete workspace folders older than STALE_WORKSPACE_SECONDS; return how many."""
    removed = fs.remove_stale_workspaces(STALE_WORKSPACE_SECONDS)
    for path in removed:
        log.info("Deleted stale workspace %s.", path.name)
    log.info("Start-up sweep deleted %d stale workspace(s).", len(removed))
    return len(removed)
