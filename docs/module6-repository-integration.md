# Module 6: Repository Integration

Phase 8 (18 Dec 2026) completes this document. The first three sections are the summary: the
contracts M6 offers, the eight M6 events of SRS 2.0 Table 2.20 with their Table 2.21
requirements, and the open dependencies. The phase sections after them hold the detail and the
evidence for each part.

Sources: SRS 2.0 Tables 2.20 and 2.21 (FR10.1 to FR10.8), Section 2.7 (REL-3 to REL-6,
SEC-1 to SEC-7), CON-3; SDS Chapter 3 Figures 3.14 to 3.19 and Section 3.5. Neither document
has a revision history; the copies in the project files are treated as the latest approved.

## M6 contracts (Phase 8)

Every M6 public business interface, who calls it, and what it promises. "Saves" lists every
database or storage write; GitHub calls go only through `app/persistence/github/client.py`.

| Contract | Callers | Input | Output | Errors | Saves | Workspace |
|---|---|---|---|---|---|---|
| `github_connections.link_installation`, `refresh_repositories`, `branches`, `revoke` (Fig. 3.14) | M6 routes | user, one-time state and installation; or a repository name | connection, repository list or branch names | `BusinessError`: forged or foreign state, not connected, not granted; GitHub errors through `failure()` | `GitHubConnection` (status, account, `repository_count`, refresh time); revoke deletes it | none |
| `github_connections.open_pull_requests(uow, project)` | M7 `scans.pull_requests` | a GitHub project | open PRs whose base is the project's branch (up to 5 pages of 100) | not a GitHub project; not connected or Invalid; GitHub error (auth failure marks Invalid) | connection marked Invalid on an auth failure only | none |
| `github_connections.failure(uow, conn, exc)` | M2 projects, M7 scans, M4 deliveries | a `GitHubError` | a `BusinessError` with GitHub's reason | n/a | marks the connection Invalid when GitHub refused the installation (FR10.7) | none |
| `local_repositories.create`, `add_version`, `delete`; `uploads.start_upload`, `put_part`, `assemble` (Fig. 3.15) | M6 routes | archive (one request or parts), name | repository with its versions | `ArchiveRejected` reason (FR10.2); name taken; linked repository can't be deleted | `LocalRepository`, `RepositoryVersion`, the latest archive in Repository Storage; a new version replaces the old archive and cancels unfinished fix work through M4 (FR3.19) | a temporary extraction folder, removed on every outcome |
| `snapshot.prepare(uow, project, ref=None)` (Figs. 3.16 to 3.19) | M7 scan, M4 fix generation and validation | project; a commit SHA, or None for the branch head; local projects always use the latest version | `Snapshot(workspace, root, revision, source_type)` | `SnapshotError` with the reason (missing archive, GitHub refusal, size limits, unsafe archive) | none | a new `scan-*` folder per job; removed by `prepare()` itself on error, otherwise by the caller's `finally: snapshot.cleanup()` |
| `changes.changed_files(uow, project, base, head, exclusions)` (Fig. 3.17) | M7 scan | saved base and head SHAs, the scan's exclusions | every change: `ChangedFile(path, status, previous_path, added_lines, has_patch)`, with the rename/exclusion rules | `SnapshotError`: not connected, GitHub refusal, 300 or more files (GitHub's limit; the scan fails rather than use a list that may be cut) | connection marked Invalid on an auth failure only | none |
| `client.post_review(..., marker=)` | M13 `pr_comments.post` only | review body, inline comments, the scan marker | `PostedReview` ids | `GitHubError`; a 422 falls back to one issue comment; an ambiguous failure is reconciled, never duplicated | nothing: M13 saves `PrComment` | none |
| `client.branch_exists`, `file_at`, `ensure_repository`, `create_fix_pull_request` | M4 `deliveries` only | scanned SHA, branch, title, file contents | `CreatedPull(number, url)` | `GitHubError` with `http_status`, GitHub's message and `branch_created`; ambiguous failures reconciled | nothing: M4 saves `Delivery` | none |
| Stored archive read (`file_store`) | M4 local patch | the project's latest version | archive bytes (read-only) | missing archive | nothing | none |

**Call direction.** M7, M4 and M13 call M6; M6 calls no other module's services except M4's
`cancel_for_new_version` on a new upload (FR3.19, the SDS 3.15 sequence). M6 never decides
finding eligibility, approves fixes, or saves `PrComment` or `Delivery`
(`tests/architecture/test_m6_boundaries.py`).

**Changed contracts in Phase 8.** None. Earlier today the owner added `ChangedFile.has_patch`
and the `PR_COMMENTS_SKIPPED` warning (PR 84).

**M5 integration (FR11.4).** M5 does not read `removed` entries or `previous_path`: the
incremental index is built from the snapshot's walk, so a removed file or a rename's old path is
simply not there, and only the M6 analysis targets are re-parsed against the saved index.
`test_m6_end_to_end.py::test_change_set_feeds_the_incremental_index` checks the hand-over with
modified, added, removed, renamed and excluded files together.

## The eight M6 events (Table 2.20) and Table 2.21

| Event | Requirement | Response in the code | Evidence |
|---|---|---|---|
| ZIP Archive Received | FR10.1 | check, extract, register; a new version cancels unfinished fix work (FR3.19) | `test_local_repositories.py` (FR3.15 to FR3.21 table); `test_archives.py` |
| ZIP Archive Rejected | FR10.2 | delete the archive and extracted files, return the reason; nothing created, previous version unchanged | `test_m6_uploads.py::test_srs_rejection_cases_return_the_reason_and_store_nothing`, `test_rejected_new_version_changes_nothing` |
| GitHub Snapshot Requested | FR10.3 | installation token, download at the selected commit, per-job workspace | `test_m6_workspaces.py` snapshot tests; `test_m6_isolation.py`; `test_m6_end_to_end.py::test_github_project_from_scan_to_pull_request` |
| Local Snapshot Requested | FR10.4 | copy the latest version into a per-job workspace; missing version fails the job | `test_local_snapshot_uses_the_latest_version`, `test_missing_local_archive_fails_with_a_clear_reason` |
| Revision Comparison Requested | FR10.5 | changes between base and head, classified, excluded files dropped; revision not found fails the scan; no Python change completes without analysis | `tests/unit/repository_integration/test_changes.py`; `test_diff_scans.py`; `test_change_set_feeds_the_incremental_index` |
| GitHub API Error or Rate Limit | FR10.6 | retry once, within the job's time limit; writes only after checking GitHub | `test_github_errors.py`, `test_github_retry.py`, `test_m6_write_retries.py` |
| GitHub Authorization Invalid | FR10.7 | mark the connection Invalid, fail the job with the reason, ask to authorize again; kept apart from rate limits and temporary failures | `test_github.py` State 3.25 tests; `test_installation_refused_while_scan_queued_fails_the_scan_and_changes_nothing`; `test_github_errors.py` classification |
| Workflow Ended | FR10.8 | delete the workspace on every outcome; a failed cleanup is logged and retried; uploaded archives stay | `test_m6_workspaces.py`; `test_validation_cancelled_by_a_new_version_still_removes_its_workspace` |

Reliability and security with these events: REL-3 to REL-6 in "Safe write retries and REL-3 to
REL-6 re-check"; SEC-1 in "Cross-account access"; SEC-2 to SEC-4 in "GitHub credentials and
HTTPS"; CON-3 and SEC-7 in "No repository code runs".

**Workspace and storage lifecycle.** Job workspaces are `scan-*` folders under `WORKSPACE_DIR`,
one per scan, validation or fix generation, deleted when the job ends whatever the outcome
(success, failure, timeout, or cancellation by a new version). A worker killed mid-job can't run
its `finally`; the start-up sweep removes folders older than 45 minutes (our safeguard, not the
FR10.8 mechanism). Repository Storage keeps only the latest archive of each local repository and
the saved index; neither is touched by workspace cleanup.

## Open dependencies and limits (Phase 8)

- **M4 (found in Phase 8, not changed here):** a validation that a new version cancels while it
  is running is saved as Completed when the worker finishes, over the cancellation. Approval is
  still refused because the scan is outdated, and the workspace is deleted. The fix belongs in
  `workflows/fix_validation.py`.
- **Not verified against live GitHub:** every GitHub behaviour here is tested against fakes
  built from GitHub's REST documentation: the compare `files` cap of 300, the missing `patch`
  for large diffs, secondary rate-limit headers, the review fallback on 422, and reconciliation
  after a lost answer. No test calls real GitHub.
- **Cross-module security gaps** (SEC-1 on other modules' routes, SEC-2 to SEC-4 for passwords
  and LLM keys, CON-3 for the other analysers, REL-6 for LLM outages) are handled in their own
  thread, not in M6.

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
  `tests/unit/repository_integration/test_github_retry.py` (writes section), `tests/outside_scope/integration/test_m6_write_retries.py`.

## Reliability with GitHub failures (REL-3 to REL-6)

`tests/business_rules/repository_integration/test_m6_reliability.py` makes GitHub fail during the snapshot, the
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

## The change set (M6 Phase 6B, FR10.5)

Table 2.20, Revision Comparison Requested: "Determine added, modified, deleted and renamed
files between the base and head revisions. GitHub projects only. Excluded files are dropped."
M6 builds it in `services/repositories/changes.py::changed_files(uow, project, base, head,
exclusions)`; the scan workflow (M7) calls it with the SHAs saved at start.

`ChangedFile` (`persistence/github/client.py`):

| Field | Meaning |
| --- | --- |
| `path` | The file's path at the head revision (for a removed file, its last path) |
| `status` | `added`, `modified`, `renamed` or `removed`. GitHub's `copied` is `added`, `changed` (mode only) is `modified`; `unchanged` entries are left out |
| `previous_path` | For a rename (or copy), GitHub's `previous_filename`; else `None` |
| `added_lines` | Head-side lines the patch adds (used by PR comments, M13) |

Every change is returned, of every file type, removed files included. Exclusions:

| Status | Old path | New path | Result |
| --- | --- | --- | --- |
| renamed | included | included | keep |
| renamed | excluded | included | keep (M5 indexes the new path) |
| renamed | included | excluded | keep (M5 drops the old entry; nothing analysed) |
| renamed | excluded | excluded | drop |
| any other | | excluded | drop |
| any other | | included | keep |

"Keep" means M6 returns the record in the change set. It does not mean "analyse". M7 alone
decides analysis targets: added, modified and renamed Python files whose (new) path is not
excluded and which M5 indexed (`workflows/scan.py::_analysis_targets`, plus the index check).
No target: the scan completes with the `NO_CHANGED_FILES` warning.

**GitHub's 300-file limit (GitHub's API limit, not an SRS requirement).** In GitHub's
"Compare two commits", `per_page` and `page` page the commits; the files list is only on the
first page and holds at most 300 files for the whole comparison, with no "more files" flag.
So `compare()` makes one request with no paging parameters, and 300 or more entries fail the
scan with "Too many changed files for a diff-aware scan: GitHub reports at most 300. Run a
full scan." Never a partial list, never a silent full scan. The check counts GitHub's
entries before exclusions, since the list GitHub sent may already be cut.

For M5 Phase 9 (incremental index): the full change list, with removed paths and
`previous_path`, is what `changes.changed_files()` returns; today the scan workflow uses it
only to derive targets, and M5 still re-checks every file against the saved index.

## PR comments (M6 Phase 7A; FR5.22, FR17.8, FR17.9)

| Who | File | Job |
| --- | --- | --- |
| M13 | `services/analysis/pr_comments.py` | Picks eligible findings (FR17.8), builds the review, saves `PrComment` rows, returns (posted, failed, skipped) |
| M7 | `workflows/scan.py` | Calls `pr_comments.post()` only when `diff["pr_comments"]` is true; turns `failed` into the `PR_COMMENTS_FAILED` warning (FR17.9) and `skipped` into the `PR_COMMENTS_SKIPPED` warning |
| M7 | `services/scans/scans.py` | Sets `diff["pr_comments"]` only for a Pull Request scan with the project setting on (FR5.22); full and revision scans never post |
| M6 | `persistence/github/client.py` | `post_review()` publishes exactly what it is given and never reads findings or the database; on a 422 it falls back to one issue comment; Phase 5B retries and reconciles |

- **Eligible (FR17.8):** Open, reported by this scan, on a line the PR added or changed (the
  head-side lines of the patch), and not already posted on this PR. A finding without a line,
  or on an unchanged line of a changed file, is not posted (fixed in Phase 7A: it used to be
  listed in the review body).
- **Failure (FR17.9):** an error or an Invalid connection gives the `PR_COMMENTS_FAILED`
  warning; the scan completes with warnings, no finding status changes and no `PrComment` row
  is saved.
- **No line-level diff (owner decision, 18 Dec 2026):** GitHub leaves out a file's `patch`
  when its diff is too large to show, and a pure rename has none (`ChangedFile.has_patch`
  is False). Its changed lines are unknown, so none of its findings is eligible. The scan
  gets a separate `PR_COMMENTS_SKIPPED` warning naming the count and up to three files, e.g.
  "1 finding not posted to #42: GitHub sent no line-level changes for app/a.py." This is a
  UX note, not the FR17.9 failure warning; finding statuses are unchanged. Like any warning,
  it makes the scan Completed with warnings.
- **Implementation limits, not SRS requirements:** at most 50 inline comments (`MAX_INLINE`);
  eligible findings beyond that are listed in the review body, at most 30 (`MAX_LISTED`),
  then "…and N more"; on a 422, everything goes into one issue comment.
- `tests/architecture/test_m6_boundaries.py::test_only_m13_selects_and_saves_pr_comments`
  checks that only `pr_comments.py` builds `PrComment` rows and calls `post_review`, and that
  the client imports no business or repository code.

## Fix delivery (M6 Phase 7B; FR9.15 to FR9.19, FR18.6, FR18.7)

| Who | File | Job |
| --- | --- | --- |
| M4 | `services/fixes/deliveries.py` | Checks the fixes are approved and the scan current (`_require`), validates the branch name and title, refuses an existing branch before any write, builds the files from the **scanned** commit, calls M6; only `_deliver()` saves the `Delivery` and links the fixes |
| M6 | `persistence/github/client.py` | `branch_exists`, `file_at`, `ensure_repository`, `create_fix_pull_request` (tree, commit whose parent is the scanned SHA, ref, PR; Phase 5B retries and reconciles); talks to GitHub only and saves nothing |
| M6 | `persistence/filesystem/archives.py`, `persistence/storage/file_store.py` | Read the stored archive for a local patch (read-only) |

- A local patch reads the stored archive, which is always the latest version. It matches the
  scanned version because `_require()` refuses with `scan_outdated` once a newer version is
  uploaded.
- **A leftover branch.** When the branch is provably ours (the ref POST succeeded, or GitHub
  showed it points at our new commit) and opening the PR then fails, the error adds "The
  branch {name} was created on GitHub. Delete it there or choose another branch name before
  trying again." CodeAudit never deletes a branch in the user's repository. When ownership
  can't be proven, only GitHub's message is shown.
- `tests/architecture/test_m6_boundaries.py::test_only_m4_saves_deliveries` checks that only
  `deliveries.py` saves a `Delivery` or calls `create_fix_pull_request`, and that the client
  imports no repository code.


## Cross-account access on the M6 routes (M6 Phase 1A, SEC-1)

SRS 2.0 Section 2.7, SEC-1: "A user shall not be able to view or change another user's
projects, repositories, uploads, scans, findings or API keys. Security testing of every API
endpoint with a second account shall find 0 successful cross-account accesses." SDS 3.5 (Data
Design): "Every user-owned table links back to a user, directly or through its project, so
each query is restricted to the owner's data (SEC-1)."

What is required and what is ours:

| Item | Classification |
|---|---|
| A second account gets no access on every endpoint | SRS requirement (SEC-1) |
| Every query is restricted through the owner link | SDS design (3.5) |
| Another user's resource answers 404, so ids aren't confirmed | Our policy |
| 409 with no GitHub connection, or a repository the caller's own installation doesn't grant; 422 for another user's upload id (ids are namespaced per user) | Existing responses, accepted because nothing is read, changed or linked |
| Ownership checks live in the business services (`owned_project`, the per-user local repository and upload lookups), never in a router | Owner-approved architecture (strict four layers) |

Route to test. Tests are in `backend/tests/business_rules/repository_integration/test_m6_cross_account.py` unless a file
is named. Each one checks that the second user is refused and that the first user's data is
unchanged afterwards. Upload cases run on local and database storage.

| Route | Test |
|---|---|
| `GET /api/github/connection` | `test_second_user_does_not_see_another_users_connection`; `test_github.py::test_connection_belongs_to_its_user_only` |
| `POST /api/github/connect` | `test_second_user_connect_flow_is_isolated` (state isolation, not resource access) |
| `GET /api/github/callback` | `test_github.py::test_state_from_another_user_is_refused` |
| `GET /api/github/repositories` | `test_second_user_cannot_list_another_users_repositories`; `test_github.py::test_connection_belongs_to_its_user_only` |
| `GET /api/github/repositories/{owner}/{repo}/branches` | `test_second_user_without_connection_cannot_list_branches`; `test_second_user_own_installation_cannot_list_another_users_branches` |
| `DELETE /api/github/connection` | `test_second_user_revoke_leaves_another_users_connection`; `test_github.py::test_connection_belongs_to_its_user_only` |
| `GET /api/local-repositories` | `test_second_user_lists_no_local_repositories`; `test_local_repositories.py::test_users_cannot_see_or_touch_each_others_repositories` |
| `POST /api/local-repositories` (another user's `upload_id`) | `test_second_user_cannot_complete_another_users_upload`; `test_local_repositories.py::test_parts_are_private_to_their_user` |
| `POST /api/local-repositories/{repo_id}/versions` (file) | `test_second_user_cannot_add_a_version_to_another_users_repository` |
| `POST /api/local-repositories/{repo_id}/versions` (another user's `upload_id`) | `test_second_user_cannot_complete_another_users_upload_as_a_version` |
| `DELETE /api/local-repositories/{repo_id}` | `test_second_user_cannot_delete_another_users_repository` |
| `POST /api/uploads` | `test_second_user_starting_an_upload_keeps_another_users_parts` |
| `PUT /api/uploads/{upload_id}/parts/{number}` | `test_second_user_cannot_write_another_users_upload_parts` |
| `GET /api/projects/{project_id}/pull-requests` | `test_second_user_cannot_list_another_users_pull_requests` (still passes after Phase 6A moved the listing into M6) |
| `GET /api/projects/{project_id}/folders` | `test_second_user_cannot_list_another_users_folders` (GitHub and local projects) |
| Every id-taking route, guessed ids 1 to 5 and a random upload id | `test_second_user_guessed_ids_get_no_access` |

Re-checked on 18 Dec 2026 against `main` after Phase 7B: the M6 routers still expose exactly
these 14 routes, and all 40 cases pass. Scope: this is the M6 routes' share of SEC-1. Scans,
findings, fixes and validations belong to other modules and are not part of this sweep.

## GitHub credentials and HTTPS (M6 Phase 1B; SEC-2, SEC-3, SEC-4)

SRS 2.0 Section 2.7.4: SEC-2 (traffic between the browser, CodeAudit, GitHub and LLM providers
can't be read or changed on the network), SEC-3 (GitHub App credentials stay unreadable to
anyone with a copy of the database, backups or logs) and SEC-4 (GitHub credentials are never
returned to the browser). SDS 3.2.1 lists HTTPS for the deployment, and SDS 3.5.4 defines
`github_connections` without any token or secret column.

| Credential | May exist | Checked by |
|---|---|---|
| App private key, App client secret | Environment secret, process memory | `test_m6_credentials.py`: every response, redirect, log line, traceback and table row across the whole flow and three failures |
| App JWT, installation token | Memory for one request | Same, using the exact JWT strings the fake received |
| User OAuth token | Memory during the callback | Same |
| `github_connections` row | Database | `test_github_connections_columns_are_pinned`: exactly the SDS 3.5.4 columns, including `repository_count` (in the 18 Dec SDS copy) |

- **Backups (SEC-3).** A backup copies the database. No table holds a credential (checked on
  every row of every table), so a backup can't either. The backup service itself isn't tested.
- **GitHub's own error text (SEC-4, added 18 Dec 2026).** Since Phase 5B a failed write shows
  GitHub's message for a 422 or 5xx. `_github_message` now removes the token our request
  carried (when it is 8 characters or longer, as every real token is), any word after "Bearer" and anything shaped like a GitHub token
  (`ghs_`, `ghp_`, `gho_`, `ghu_`, `ghr_`, `github_pat_`) before the text is used.
  `test_write_error_messages_hold_no_header_or_token` failed on 3 of 6 statuses before the
  change. GitHub isn't known to echo tokens; this is an engineering safeguard.
- **HTTPS (SEC-2).** In production, settings refuse to load unless `FRONTEND_URL`, every
  `CORS_ORIGINS` entry, `GITHUB_API_URL` and `GITHUB_WEB_URL` start with `https://`
  (`config.py::_https_in_production`, `tests/outside_scope/unit/test_config.py`). Cookies are `Secure` in
  production (`test_cookies_are_secure_in_production`). This is a configuration check; TLS
  versions (CI-1, CI-2) come from the hosts, not our code.
- **Committed files.** `tests/outside_scope/unit/test_committed_credentials.py` finds no real GitHub token or
  private key in tracked files; the test key is generated at run time.
- **Scope.** M6's GitHub paths only. The LLM provider path of SEC-2 and SEC-4, and passwords and
  LLM keys under SEC-3, belong to M1 and M4.

## No repository code runs, workspace isolation (M6 Phase 1C; CON-3, SEC-7)

SRS 2.0: CON-3 ("Target repository code, including any plugins or tool configuration files
found in the repository, shall not be executed or loaded") and SEC-7 (code in a repository
can't run on CodeAudit's servers or read or write files outside its own job workspace).
Table 2.21 repeats CON-3 for FR10.8 and FR9.9. SDS 3.5 lists temporary worker workspaces as
isolated per-job folders, and says archives are extracted only after every entry is checked
to stay inside the target folder.

| Check | Test (`backend/tests/business_rules/repository_integration/test_m6_isolation.py` unless named) | Classification |
|---|---|---|
| A hostile local repository (setup.py, conftest.py, site/user customize, `.pth`, package, plugin, and pylint/mypy config with plugins and init hooks) runs nothing during upload, snapshot, M5 indexing and real STATIC | `test_scan_runs_no_repository_code_or_tool_configuration` | SRS requirement (CON-3) |
| The same during M4 fix validation | `test_validation_runs_no_repository_code` | SRS requirement (CON-3) |
| The same repository downloaded from GitHub runs nothing during a full scan | `test_github_snapshot_runs_no_repository_code` (added 18 Dec 2026) | SRS requirement (CON-3) |
| Escaping uploads (`../`, absolute, backslash, symlink, device) are refused through the API, as a repository and as a version, and leave no file | `test_escaping_archive_is_rejected_and_leaves_no_file` | FR10.2 (SRS requirement: reject, delete, give the reason); SEC-7 security outcome; SDS archive-handling design. The five entry kinds are coverage examples and safeguards, not five separate SRS requirements |
| The same entries in a GitHub download are refused, leave no file and no workspace | `test_escaping_github_download_is_refused_and_leaves_no_file` (added 18 Dec 2026) | SEC-7 and FR10.3 (SRS requirements); FR10.8 for the workspace removal. The entry kinds are coverage examples |
| Snapshot roots are inside `WORKSPACE_DIR`, and M5 reads only under the root, for local and GitHub projects | `test_snapshot_root_is_inside_the_workspace_and_m5_reads_only_there`, `test_github_snapshot_root_is_inside_the_workspace_and_m5_reads_only_there` | SEC-7 (SRS requirement) and SDS 3.5 (design) |
| A relative import climbing above the root reads nothing outside | `test_relative_import_above_the_root_reads_nothing_outside` | SRS requirement (SEC-7) |
| Business code uses no `httpx`, `zipfile`, `shutil`, `tempfile`, `os`, `importlib`, `subprocess` or `open()` | `tests/architecture/test_layers.py::test_every_module_follows_the_layer_rules`, `::test_business_does_no_direct_file_io` | Owner-approved architecture rule; not a direct CON-3 or SDS 3.5 requirement |
| M6 routers import only M6 services, entities, exceptions and transactions | `tests/architecture/test_m6_boundaries.py::test_m6_routers_use_only_m6_services` | Owner-approved architecture (`MODULE_LAYER_MAPPING.md`, not named by the SDS) |

Classifications follow the owner's review of 18 Dec 2026. What the markers prove: none of these CodeAudit paths ran or loaded the files. They don't
prove that every possible way of loading Python is impossible. Not exercised: the
ARCHITECTURE, SE_STANDARDS and ML analysers, and M4's patch and Pull Request delivery. These results don't show that every analyser and workflow is isolated.

## GitHub connection requirements and states (M6 Phase 2B)

SRS 2.0 Table 2.6 (FR3.7 to FR3.14), Table 2.7 (E3.16), Table 2.10 (FR4.8 to FR4.10), Table
2.20/2.21 (FR10.7) and SI-1.4; SDS 3.4.1.3 Sequence 3.14 and 3.4.1.4 State 3.25. The
requirement-to-test table is the module docstring of
`backend/tests/functional/repository_integration/test_github.py`; every row names a real test.

Re-checked on 18 Dec 2026 after Phase 7B. Three gaps were filled, all tests only:

- **FR3.7 and SI-1.4.** FR3.7 says the exact permissions are listed under External
  Interfaces. SI-1.4 names them: Metadata (read), Contents (read and write), Pull requests
  (read and write). `test_permissions_are_exactly_those_of_si_1_4` pins `PERMISSIONS` to that
  list; before, the test only compared the page with the code's own list.
- **State 3.25, Invalid to removed on account deletion.** SDS 3.4.1.4: "Revoking the
  authorization or deleting the account removes it." Only the Connected case of account
  deletion had a test; `test_state_invalid_removed_on_account_deletion` adds the Invalid one.
- **FR3.13 covers the local list too.** The existing Vitest test in `LocalReposTab.test.tsx`
  is now mapped next to the GitHub list's test.

No bug found.

## Local uploads and the version lifecycle (M6 Phase 3A)

SRS 2.0 Table 2.6 (FR3.15 to FR3.21), Table 2.10 (FR4.11), Table 2.20 (ZIP Archive
Received, ZIP Archive Rejected) and Table 2.21 (FR10.1, FR10.2); SDS 3.4.1.1 Activity 3.4,
3.4.1.3 Sequence 3.15 and 3.5.6 `repository_versions`. The requirement-to-test table is the
module docstring of `backend/tests/functional/repository_integration/test_local_repositories.py`.

The limits, kept apart:

| Limit | Value | Source | Classification |
|---|---|---|---|
| Extracted size | 50 MB | FR3.17 | SRS requirement |
| Python files | 500 (at least one) | FR3.17 | SRS requirement |
| Unique names per user | | FR3.17 | SRS requirement |
| Compressed upload | 50 MB | SDS 3.5.6 `archive_size_bytes` (max 50 MB) | SDS design limit |
| Entries | 20,000 (`UPLOAD_MAX_ENTRIES`) | Not in SRS 2.0 or SDS Chapter 3 | Engineering safeguard |
| Links, devices, encryption, backslash paths, understated headers | rejected | Not named by the SRS | Engineering safeguards |
| Path escape | rejected | FR10.2 business rule | SRS requirement |

Re-checked on 18 Dec 2026 after Phase 7B. Every row of the docstring table names a real test.
Two gaps were filled, tests only:

- **SDS 3.5.6 stored sizes.** `test_version_row_records_the_sds_3_5_6_sizes` checks that a
  version row holds the compressed size in `archive_size_bytes`, the sum of the files in
  `extracted_size_bytes` and the `.py` count in `python_file_count`. Swapping the two sizes in
  the service failed only this test.
- **FR3.16 "visible only to the user who uploaded them"** is now mapped to the existing
  cross-account tests.

No bug found.

## Upload progress and PER-3 (M6 Phase 3B)

SRS 2.0 FR3.18 ("display upload progress and then confirm success or state why the archive
was rejected") and PER-3 ("Validation of an uploaded archive within the supported limits
shall begin within 5 seconds of the upload reaching the server"); SDS Sequence 3.15.

- **FR3.18** is covered by four Vitest tests in `LocalReposTab.test.tsx`: progress then
  success for a new repository, the rejection reason for a refused archive, progress and the
  result for a new version, and the reason for a rejected version with the current one kept.
- **PER-3** has two `benchmark` tests, both in the normal suite and in CI:
  - `test_per3_validation_starts_within_5_seconds_of_the_final_part`: a 48 MB archive sent
    in 4 MB parts; the clock starts when the last part's PUT returns.
  - `test_per3_single_request_upload_starts_validation_within_5_seconds` (added 18 Dec
    2026): an archive of up to 4 MB (the browser's single-request size) sent in one request,
    as a new repository and as a new version. The clock starts before the request is sent,
    so the time is an upper bound. Before this, the single-request path, which PER-3 also
    covers, had no timing test.

Local results on 18 Dec 2026: parts, local storage start 0.10 s (finish 0.03 s); database
storage start 0.49 s (finish 0.02 s). Single request: 0.03 to 0.05 s on both backends. Not
measured on the deployed host.

## M6/M7 boundary re-check (M6 Phase 4A)

SRS 2.0 Table 2.20 (GitHub Snapshot Requested, Local Snapshot Requested), Table 2.21 (FR10.3,
FR10.4) and Table 2.25 (FR12.3: "At most 50 MB total extracted size and 500 Python files after
exclusions"); SDS Sequence 3.16 (the scan fails on a size limit). Re-checked on 18 Dec 2026
after Phase 7B:

- All three callers (`workflows/scan.py`, `fix_validation.py`, `fix_generation.py`) call
  `select_targets()` right after `prepare()`, inside the block that cleans the workspace. The
  Phase 6B change set kept this order.
- Revision handling is unchanged: a full scan resolves the branch head once in the worker, a
  diff-aware scan and a validation use the saved SHA, and a local project uses its latest
  version.
- **Gap filled.** FR12.3 says "at most", but no test showed that a repository exactly at the
  limits is analysed. `tests/outside_scope/unit/test_targets.py::test_exactly_at_both_limits_is_accepted`
  checks both limits and one past each; changing `>` to `>=` in `select_targets()` fails it.

## Workspace cleanup re-check (M6 Phase 4B)

SRS 2.0 Table 2.20, Workflow Ended ("Delete the snapshot and temporary files ... Cleanup
failure is logged and retried"), and FR10.8 ("delete a job's workspace when its scan or fix
workflow ends, whatever the outcome"); SDS 3.5 Temporary Worker Workspaces ("deleted when the
job ends"). Re-checked on 18 Dec 2026 after Phase 7B.

| Behaviour | Classification | Tests |
|---|---|---|
| A scan deletes its workspace on every outcome (completed, snapshot, targets, indexing, analysis, timeout) | SRS requirement (FR10.8) | `test_m6_workspaces.py::test_scan_workspace_is_removed_on_every_outcome` |
| A fix validation deletes its workspace, completed or failed | SRS requirement (FR10.8) | `test_validation_workspace_is_removed` |
| Fix generation deletes its workspace, completed or stopped by an error (added 18 Dec 2026) | SRS requirement (FR10.8) | `test_fix_generation_workspace_is_removed`; `test_m6_snapshot_split.py::test_limit_failure_still_cleans_the_workspace_for_fix_generation` |
| A failed cleanup is logged and retried once | SRS requirement (Table 2.20) | `tests/unit/repository_integration/test_workspace.py` remove_tree tests; `test_failed_first_cleanup_is_retried_and_the_scan_keeps_its_status` |
| A cleanup failure never changes the job's result | Our policy | `test_cleanup_that_keeps_failing_never_changes_the_scan_result` |
| The start-up sweep deletes `WORKSPACE_DIR` folders older than 45 minutes | Engineering safeguard (FR12.7's 30 minutes plus a margin); not a replacement for FR10.8 | `tests/unit/repository_integration/test_workspace.py` sweep tests |

**Gap filled.** Fix generation (M4) makes its own snapshot, but only its limit-failure path had
a cleanup test. The new test covers a completed generation and one stopped by an indexing error;
removing the `finally` cleanup fails both.

**Fixed in M4 (18 Dec 2026).** An indexing error inside fix generation used to leave the
workflow and keep the fix cards `GENERATING`. M4's `workflows/fix_generation.py` now catches it
and marks each live card Failed with a reason, so Retry is offered (SRS E9.3; SDS Figure 3.22:
a suggestion is Generating until it becomes Ready or Failed). The workspace is still deleted;
the indexing-fails test checks both.

## Safe write retries and REL-3 to REL-6 re-check (M6 Phase 5B)

SRS 2.0 Table 2.20, GitHub API Error or Rate Limit (FR10.6); Table 2.18 FR9.15 and FR9.16;
FR17.9 (M13); Section 2.7.1 REL-3 to REL-6. Re-checked on 18 Dec 2026 after Phase 7B.

| Behaviour | Classification | Tests |
|---|---|---|
| A write is retried at most once: a confirmed rate limit after the wait, an ambiguous failure only after GitHub shows nothing was made | SRS requirement (FR10.6) for the retry; checking first is our safeguard against duplicates | `tests/unit/repository_integration/test_github_retry.py` |
| Only a branch, PR, review or comment that is provably ours is reused (`_our_branch`, `_our_pull`, `_our_review`, `_our_comment`; the hidden `codeaudit-scan:{id}` marker comes from M13) | Engineering safeguard; FR9.16 ("never pushes to an existing branch") | `test_github_retry.py`; `test_m6_write_retries.py` |
| An existing branch is refused before any write | SRS requirement (FR9.15) | `test_pre_existing_branch_is_refused_before_any_write` |
| A failed delivery leaves fixes Approved; a reconciled PR gives one Delivery | M4 contract with M6 | `test_delivery_failure_leaves_fixes_approved`, `test_reconciled_pr_gives_exactly_one_delivery` |
| A failed comment is a warning; findings unchanged | SRS requirement (FR17.9, M13) | `test_review_list_unreadable_means_no_retry`; `test_diff_scans.py::test_comment_failure_is_a_warning` |
| A failed scan changes no settings, earlier scans or finding statuses, and marks nothing Fixed | SRS requirement (REL-3) | `test_m6_reliability.py::test_failed_scan_changes_nothing_earlier` (snapshot, comparison, authorization, rate limit) |
| The same for a failed validation, with its stage and reason saved (added 18 Dec 2026) | SRS requirement (REL-3, REL-4) | `test_failed_validation_changes_nothing_earlier` |
| A failure is saved with stage and reason and shown within 10 seconds | SRS requirement (REL-4) | `test_github_failure_is_recorded_with_stage_and_reason`; Vitest `scans.test.tsx` "shows a GitHub failure reason on the next poll" (`POLL_MS` 5 s); validation and fix pages poll every 3 s |
| A failed scan or validation restarts without re-entering settings | SRS requirement (REL-5) | `test_failed_scan_can_start_again_with_the_same_configuration`, `test_failed_validation_can_be_retried` |
| With GitHub down, local uploads, local scans and findings still work | SRS requirement (REL-6, GitHub half) | `test_github_outage_breaks_only_github_operations` |

**Gap filled.** REL-3 and REL-4 name validation jobs as well as scans, but only scans had a test
that the earlier data stays as it was. The new test makes GitHub fail while a validation
prepares the scanned code and checks the saved stage, reason and finish time, and that settings,
scans, finding statuses and the fix card are unchanged.

**Not covered here.** REL-6's LLM half (a provider outage) belongs to M4. The validation page's
3-second poll is set by M4; its failed-run display has a Vitest test (E9.12) but no timing
assertion.

## PR listing and resolved revisions re-check (M6 Phase 6A)

SRS 2.0 Table 2.12: FR6.11 ("list the repository's open Pull Requests whose base is the
project's branch"), FR6.12 ("Base and head must differ and exist"), FR6.13; LI-7. Re-checked on
18 Dec 2026 after Phase 7B.

| Behaviour | Classification | Tests |
|---|---|---|
| Only open Pull Requests on the project's branch are listed; M6 checks the connection and repository access | SRS requirement (FR6.11); M6 serving M7 is the SDS module split | `test_pr_list_shows_only_open_prs_on_the_project_branch`, `test_pr_list_needs_a_github_project_and_a_valid_connection`; `test_m6_boundaries.py::test_scans_service_does_not_list_pull_requests_itself` |
| Open Pull Requests past GitHub's first page of 100 are listed (added 18 Dec 2026) | SRS requirement (FR6.11) | `tests/unit/repository_integration/test_github_pull_list.py` |
| Listing stops after 5 pages (500 Pull Requests) | Engineering safeguard, not an SRS limit | `test_listing_stops_after_five_pages` |
| A closed PR or one on another base is refused at start | SRS requirement (FR6.11, FR6.13) | `test_closed_pr_or_other_base_is_refused_at_start` |
| Base and head must exist and resolve to different commits; no scan row otherwise | SRS requirement (FR6.12) | `test_revisions_must_resolve_to_different_commits`, `test_missing_base_or_head_is_refused`, `test_missing_revision_creates_no_scan` |
| The worker uses the SHAs saved at start | SDS Sequence 3.17 | `test_scan_uses_the_saved_shas_after_the_branch_moves` |
| PR comments only in Pull Request mode | SRS requirement (FR6.13) | `test_revision_scan_never_posts_comments` |
| Diff-aware scans are for GitHub projects only | SRS limitation (LI-7) | `test_local_projects_have_no_diff_aware`; Vitest `scans.test.tsx` (local project: Full only) |

**Gap filled.** Every test only listed one page of Pull Requests, so nothing showed that a
repository with more than 100 open Pull Requests lists them all. The new unit tests cover two
pages, a full last page, and the 5-page cap; making the client stop after one page fails all
three.

**Prompt correction.** The prompt says a missing revision gives a 400; the code answers 422
`github_error` with GitHub's message, as the section above records. Behaviour unchanged.

## Change set, PR comments and fix delivery re-check (M6 Phases 6B, 7A, 7B)

SRS 2.0 Table 2.20 FR10.5; Table 2.12 FR6.13; FR5.22; FR17.8 ("Eligible means Open, on a line
changed in the Pull Request, and not already posted there"), FR17.9; Table 2.18 FR9.15 to
FR9.19; FR18.6, FR18.7. Re-checked on 18 Dec 2026 after Phase 7B.

Every test the three prompts name exists and passes, with one exception that was never added
on purpose: 7B's `test_retry_after_timeout_creates_one_pull_request` is the same case as 5B's
`tests/unit/repository_integration/test_github_retry.py::test_pr_open_timeout_where_the_pr_exists_makes_no_second_pr`
(one PR POST, the found PR's number and URL returned), as the 7B prompt allowed.

| Behaviour | Classification | Tests |
|---|---|---|
| All four statuses and `previous_path`; exclusions follow the rename table; one compare request; 300 or more files fails the scan | SRS requirement (FR10.5); the 300-file rule is GitHub's API limit | `tests/unit/repository_integration/test_changes.py`; `test_too_many_changed_files_fails_the_scan` |
| Only added, modified and renamed Python files are analysed, with the whole repository as context | SRS requirement (FR6.13) | `test_only_added_modified_and_renamed_python_files_are_analysed`, `test_diff_scan_still_has_the_whole_repository_as_context` |
| Only Open findings on a changed line, not already posted, are commented; full and revision scans never post | SRS requirement (FR5.22, FR17.8) | the comment tests in `test_diff_scans.py` |
| A changed file whose diff GitHub leaves out (too large, or a pure rename) is analysed, but none of its findings is commented; a `PR_COMMENTS_SKIPPED` warning says why (added 18 Dec 2026) | SRS requirement (FR17.8, FR6.13); the warning is the owner's decision | `test_changed_file_without_a_patch_is_analysed_and_skipped_with_a_warning`, `test_skipped_and_posted_findings_in_one_scan`; `tests/unit/repository_integration/test_changes.py::test_a_file_without_a_patch_is_marked_as_lines_unknown`, `test_skipped_warning_names_up_to_three_files` |
| A failed comment is a warning and changes no status | SRS requirement (FR17.9) | `test_comment_failure_changes_no_finding_status`, `test_invalid_connection_gives_a_warning_not_a_failure` |
| Fix delivery: branch from the scanned commit, existing branch refused before any write, PR number and link, nothing saved on failure, local patch only of approved fixes against the scanned version | SRS requirement (FR9.15 to FR9.19, FR18.6, FR18.7) | `test_validation.py` delivery tests; Vitest `fixes.test.tsx` (PR link, "git apply") |
| Only M13 selects and saves PR comments; only M4 saves deliveries | SDS module split | `test_m6_boundaries.py::test_only_m13_selects_and_saves_pr_comments`, `test_only_m4_saves_deliveries` |

**Gap filled.** No test covered a changed file without a `patch`. GitHub leaves it out when a
file's diff is too large, and a pure rename has none. The new tests show the file is still
analysed but none of its findings is commented, because no changed line is known; they fail if
eligibility falls back to "any line of a changed file".

**Owner decision (18 Dec 2026).** The user is now told why: the scan gets a
`PR_COMMENTS_SKIPPED` warning (see "PR comments" above). This is the one app code change in
this re-check: `ChangedFile.has_patch` (M6 client), the skipped list from `pr_comments.post()`
(M13) and the warning in `workflows/scan.py` (M7).
