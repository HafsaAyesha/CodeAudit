# Module 6: Repository Integration

This document grows with the M6 plan; Phase 8 completes it.

## M6/M7 boundary (M6 Phase 4A)

Module 6 gets the code into a new temporary workspace. Module 7 decides which files a job
analyses. Every caller (`workflows/scan.py`, `workflows/fix_generation.py`,
`workflows/fix_validation.py`) calls the two in this order, inside the block that deletes the
workspace:

```python
snapshot = prepare(uow, project, ref=ref)                    # M6
selection = select_targets(snapshot.root, exclusions)         # M7
```

| Module | Function | Returns | Owns |
| --- | --- | --- | --- |
| M6 | `services/analysis/snapshot.py::prepare(uow, project, ref=None)` | `Snapshot(workspace, root, revision, source_type)` with `cleanup()` | Local archive copy or GitHub download (access checked again, branch head resolved when `ref` is None), safe extraction, the 200 MB download cap and the extraction size check (FE-2, FR10.3, FR10.4) |
| M7 | `services/scans/targets.py::select_targets(root, exclusions)` | `TargetSelection(target_files, extracted_size, python_file_count)` | Exclusions, the 50 MB and 500-Python-file limits after exclusions, and "no Python files left" (FR12.3) |
| M6 | `services/repositories/github_connections.py::open_pull_requests(uow, project)` (M6 Phase 6A) | The open Pull Requests whose base is the project's branch (FR6.11, E6.6) | The GitHub-project check, the connection check ("GitHub authorization required."), repository access and the GitHub call. M7's `scans.pull_requests()` and its route only pass it on |

Both raise `SnapshotError` (defined in `snapshot.py`); its message becomes the job's failure
reason. If `prepare` fails it removes its own workspace. If `select_targets` fails, the caller's
cleanup removes it.

Revisions: a full GitHub scan passes `ref=None` and stores the resolved branch head; a
diff-aware scan passes the head SHA saved when it started; fix generation and validation pass
the scanned commit for GitHub projects; a local project always uses its latest version
(`v<N>`).

## Workspace cleanup (M6 Phase 4B)

Table 2.20, Workflow Ended: "Delete the workspace and temporary files. Cleanup failure is
logged and retried; uploaded local archives remain in storage."

- `persistence/filesystem/workspace.py::remove_tree(path)` deletes a workspace. A failure is
  logged as a warning and retried once after 0.5 s; if the retry fails it is logged as an
  error and the function returns `False`. It never raises. `Snapshot.cleanup()` and
  `prepare()`'s error path both use it, so every scan, fix generation and validation outcome
  (completed, failed at any stage, timed out) removes its `scan-*` folder.
- **Our policy, not the SRS's:** a cleanup failure never changes the job's result. A scan that
  completed stays completed; the folder is left for the start-up sweep.
- **Start-up sweep.** A `finally` block doesn't run when a worker process is killed. When a
  worker starts (Celery `worker_ready`, in the main process of the prefork pool, before it
  takes any task), `workflows/maintenance.py::sweep_stale_workspaces()` deletes the direct
  child folders of `WORKSPACE_DIR` older than 45 minutes
  (`persistence/filesystem/workspace.py::remove_stale_workspaces`). Files, symbolic links and
  anything outside `WORKSPACE_DIR` are left alone; Repository Storage, the database and the
  system temp folder are never touched.
- **45 minutes is our safeguard, not an SRS timeout:** the 30-minute job limit (FR12.7) plus a
  15-minute margin. A folder's modification time changes only when entries directly inside it
  change, so age is a policy, not proof that no job is using the folder; it is safe because no
  job may run past 30 minutes and the sweep runs only at worker start.

## GitHub errors and retries (M6 Phase 5A, FR10.6)

Table 2.20, GitHub API Error or Rate Limit: "Retry once; stop if the job's execution limit
would be passed; then fail with GitHub's message." Everything is in
`persistence/github/client.py`.

- `classify(response)` follows GitHub's "Rate limits for the REST API". Rate limits are
  decided first: 403 or 429 with `x-ratelimit-remaining: 0` is a primary limit; 403 or 429
  with `retry-after`, or whose message mentions a secondary rate limit, and any other 429, is
  a secondary limit. Then 401 is `auth`, another 403 `permission`, 5xx `temporary`, and other
  4xx `client_error`. `_check` builds on it, so a secondary limit never marks a connection
  Invalid (it used to, on installation calls). `GitHubError.http_status` keeps GitHub's own
  status; `status` keeps its earlier values.
- Read calls (every GET, and the installation-token POST, which is harmless to repeat) go
  through `_request`, which retries once: after `x-ratelimit-reset` for a primary limit, after
  `retry-after` (or the reset time, or 60 seconds) for a secondary limit, and after 1 second
  for a 5xx or a network error. `auth`, `permission` and `client_error` are never retried.
- **Deadline.** Scans and validations enter `github.deadline(deadline)` with the job's
  deadline (FR12.7, 30 minutes). Neither a request (its timeout is cut to what remains) nor a
  wait goes past it; if the wait would, the call fails at once with GitHub's message. Outside
  a job (API requests, and fix generation, whose worker task has no job deadline) each call
  has its own 60-second budget, **our safeguard, not an SRS number**.
- The zipball download is retried only before any byte is written; a failure after that
  deletes the partial file and fails.
- The OAuth code exchange is never repeated after an unclear failure (the code is
  single-use): a timeout, network error or 5xx gives "GitHub authorization could not be
  completed. Try again." Only a confirmed rate limit, where GitHub did nothing, is retried
  once (Phase 5B).
- Every network error becomes `GitHubError("GitHub could not be reached while trying to
  ...", 503, temporary=True)`, without the httpx error text or chained traceback (a URL can
  hold a token). No raw httpx exception leaves the client.

## Safe write retries (M6 Phase 5B, FR10.6, FR9.15, FR9.16, FR17.9)

Writes go through `_write` in `persistence/github/client.py`. A **confirmed rate limit**
means GitHub did nothing: wait as for reads, then retry once. A **timeout, network error or
5xx** is ambiguous, because GitHub may have done it, so GitHub is checked first:

| Write | After an ambiguous failure |
|---|---|
| Create tree, create commit | Retry once: both are content-addressed, so a repeat creates nothing new |
| Create branch ref | Read the ref. Ours (points at the commit we just created): continue. Missing: retry once. Points elsewhere: "Branch already exists." |
| Open PR | List open PRs for `{owner}:{branch}` into the base branch. Ours only if exactly one, with our new commit as `head.sha` and the project's repository as base: use it. None: retry once. Anything else: refuse |
| Post review | List every review (all pages). Ours only if by `{github_app_slug}[bot]`, on this commit and carrying this scan's marker: use it. None: retry once |
| Fallback PR comment | The same on the PR's issue comments |

- If the check itself can't read GitHub, nothing is retried: the write fails with "GitHub may
  have created the Pull Request, but CodeAudit couldn't confirm it. Check the repository
  before trying again." (or the matching branch and comment messages). Absence must be proven
  before a second write.
- The "is it ours" checks are small named functions: `_our_branch`, `_our_pull`,
  `_our_review`, `_our_comment`.
- **The marker.** M13 (`pr_comments.py`) ends the review body with the hidden line
  `<!-- codeaudit-scan:{scan.id} -->` and passes it to `post_review(..., marker=)`. The client
  only matches it (by containment, so the fallback comment, which appends the inline comments
  after the body, matches too). An older review with the same text but another scan's marker
  is never adopted.
- A final failure keeps GitHub's status in `http_status`, and a 5xx on a write adds GitHub's
  own message: "GitHub could not open the pull request (HTTP 503): Service unavailable." A
  plain 403 on a write is still the permission message; a 403 that is a secondary rate limit
  is now a rate limit (it used to be reported as missing permission).
- `GitHubError.branch_created` is set when our branch exists and opening the PR then failed
  (for Phase 7B).
- No business code changed for failures: M7 fails the scan with the message, deliveries leave
  fixes Approved (E9.16), and M13 turns a comment failure into a warning (FR17.9). Tests:
  `tests/unit/test_github_retry.py` (writes section), `tests/integration/test_m6_write_retries.py`.

## Reliability with GitHub failures (REL-3 to REL-6)

`tests/integration/test_m6_reliability.py` makes GitHub fail during the snapshot, the
comparison of a revisions scan, authorization and after a failed retry. The failed scan is
saved with its stage, reason and end time (REL-4; the frontend shows it on the next 5-second
poll, `scans.test.tsx`); earlier scans, finding statuses and settings are unchanged and no
finding is marked Fixed (REL-3); the same scan request and a validation retry work once
GitHub is back (REL-5); with GitHub unreachable, local uploads, scans and findings work, the
GitHub tab shows the error and keeps the connection, and a GitHub scan is refused with
GitHub's message (REL-6). Starting a GitHub scan checks access first (FR3.11), so during an
outage the scan is refused at once rather than saved as Failed.

## Revisions resolve to different commits (M6 Phase 6A, FR6.12)

In revision mode `scans.resolve_diff` (M7) first refuses two equal names ("Base and head must
be different."), then resolves both on GitHub; a missing one is a 422 `github_error` with
GitHub's message ("... was not found."). Only when both resolved does it compare the SHAs:
two names for one commit (a branch and its head SHA) are refused with "Base and head point to
the same commit." No scan row is created when any of these fails. The scan stores the
resolved SHAs, and the worker compares and downloads those, even if a branch moves after the
scan was queued. `tests/architecture/test_m6_boundaries.py` checks that the scans service
never calls the GitHub client's PR list itself.

