# CodeAudit test report

Test results for CodeAudit against the functional requirements of the SRS 2.0
(FA23-BSE-(035,018)), as of 29 November 2026 (commit on `main` after PR #15).

## Summary

| Suite | Tests | Result |
| --- | --- | --- |
| Backend (pytest, PostgreSQL 16, Redis) | 244 | 244 passed |
| Frontend (Vitest, Testing Library) | 64 | 64 passed |
| Static checks | ruff check, ruff format, oxlint, TypeScript build | clean |
| Live deployment smoke test (Vercel) | 9 checks | 9 passed, see below |

Of the 192 functional requirements (FR1.1 to FR19.9):

| Result | Requirements |
| --- | --- |
| Implemented, automated tests pass | 188 |
| Partial | 2 (FR19.1, FR19.2) |
| Not implemented | 2 (FR19.8, FR19.9) |

All 192 come from the SRS. FR11.4 (Module 5) was completed on 16 Dec 2026
([issue 31](https://github.com/HafsaAyesha/CodeAudit/issues/31)). The four that are not
complete belong to the offline evaluation pipeline (Module 10), which the SDS places outside the
deployed system.

## How the system was tested

- **Backend.** Each test runs the FastAPI app in-process against a real PostgreSQL database that
  is emptied between tests. Background jobs (scans, fix generation, validation) run inline in
  the test instead of through Celery. The analysers run for real on a seeded repository with
  known problems (`backend/tests/fixtures/sample_repo`).
- **External services are replaced by fakes.** The GitHub API is replaced by a fake transport or
  monkeypatched functions, LLM providers by recorded HTTP responses, and SMTP by an outbox. So
  the GitHub and LLM requirements are verified against the documented API behaviour, not
  against the live services. The CodeAudit GitHub App is not registered yet.
- **ML classifier.** No fine-tuned model exists, so the classifier is tested with a fake
  predictor, plus one test that runs the real GraphCodeBERT forward pass on a tiny randomly
  initialised model when PyTorch is installed. The test is skipped in CI, which does not
  install PyTorch.
- **Frontend.** Pages are rendered with Testing Library against a mocked API client and driven
  with simulated user events.
- **CI.** GitHub Actions runs both suites, the linters and the type check on every pull
  request.

Tests are organised by module rather than one test per requirement, so the table below names
the test files that cover each module.

## Live deployment smoke test

Run against https://codeaudit-seven.vercel.app on 29 November 2026.

| Check | Result |
| --- | --- |
| Frontend pages and client-side routes load | Passed |
| `GET /api/health/ready` reports the database reachable | Passed |
| Register, log in, load the profile | Passed |
| Upload a small ZIP in one request | Passed |
| Upload a 9.4 MB ZIP in 4 MB parts (over Vercel's 4.5 MB request limit) | Passed |
| Create a local project | Passed |
| Start a scan (queued in Redis) | Passed |
| Request a password-reset email | Passed (email received) |
| Reset link opens the reset form while signed out | Passed after PR #14 |

Not yet verified live: the analysis worker is not deployed, so scans, AI fixes and
validations stay queued in production (backlog). GitHub features need the GitHub App to be
registered first.

## Defects found and fixed during testing

| Defect | Found by | Fix |
| --- | --- | --- |
| Reset link opened Log In instead of the reset form when signed out | Live test | PR #14 |
| Reset email sometimes not sent on Vercel (background task frozen after the response) | Live test | PR #15 |
| Startup migrations unsafe over Neon's pooled connection | Deployment review | PR #13 |
| Celery refused Upstash's `rediss://` URL | Deployment review | PR #13 |
| ZIP uploads over 4.5 MB rejected by Vercel | Deployment review | PR #12 (uploads in parts) |
| A provider's error text could carry the user's LLM key into the fix card and `llm_requests` (SEC-3, SEC-4; safeguard) | `test_llm_credentials.py`, 18 Dec 2026 | `without_key()` in the LLM adapters |
| Production accepted `http://` LLM provider URLs (SEC-2, CI-2) | Cross-module re-check, 18 Dec 2026 | `config.py::_https_in_production` |

## Results by requirement

### Register (MK1)

Tests: backend test_auth.py; frontend App.test.tsx.

| Requirement | Description | Result |
| --- | --- | --- |
| FR1.1 | The system shall allow the user to enter their full name. | Implemented, tests pass |
| FR1.2 | The system shall allow the user to enter their email address. | Implemented, tests pass |
| FR1.3 | The system shall allow the user to enter a password. | Implemented, tests pass |
| FR1.4 | The system shall allow the user to confirm the password. | Implemented, tests pass |
| FR1.5 | The system shall create a CodeAudit account when all registration fields are valid. | Implemented, tests pass |
| FR1.6 | The system shall provide a link from Register to Log In. | Implemented, tests pass |

### Log In and password recovery (MK2)

Tests: backend test_auth.py; frontend App.test.tsx.

| Requirement | Description | Result |
| --- | --- | --- |
| FR2.1 | The system shall allow the user to enter their registered email address. | Implemented, tests pass |
| FR2.2 | The system shall allow the user to enter their password. | Implemented, tests pass |
| FR2.3 | The system shall validate the credentials and, if valid, start a session and open the Projects screen (MK4.1). | Implemented, tests pass |
| FR2.4 | The system shall restrict all screens except Register, Log In and password recovery to logged-in users. | Implemented, tests pass |
| FR2.5 | The system shall provide a link from Log In to Register. | Implemented, tests pass |
| FR2.6 | The system shall provide a "Forgot password?" link that opens MK2.2. | Implemented, tests pass |
| FR2.7 | The system shall allow the user to enter the email address of their account to recover the password. | Implemented, tests pass |
| FR2.8 | The system shall email a single-use password reset link if the address belongs to an account. | Implemented, tests pass |
| FR2.9 | The system shall allow the user to set a new password through a valid reset link (MK2.3). | Implemented, tests pass |
| FR2.10 | The system shall provide a Back to Log In link on the Forgot Password screen. | Implemented, tests pass |

### Profile and Settings (MK3)

Tests: backend test_profile.py, test_github.py, test_local_repositories.py, test_archives.py, test_ai_fixes.py; frontend repositories.test.tsx, repositories.test.ts.

| Requirement | Description | Result |
| --- | --- | --- |
| FR3.1 | The system shall display the user's full name and email address. | Implemented, tests pass |
| FR3.2 | The system shall allow the user to update their full name and email address. | Implemented, tests pass |
| FR3.3 | The system shall allow the user to change their password after entering the current password. | Implemented, tests pass |
| FR3.4 | The system shall allow the user to save application settings (theme and default findings filters). | Implemented, tests pass |
| FR3.5 | The system shall allow the user to log out. | Implemented, tests pass |
| FR3.6 | The system shall allow the user to permanently delete their account after confirming with their password. | Implemented, tests pass (blocked while a scan, fix generation, validation or Pull Request creation runs, since Module 1 Phase 4) |
| FR3.7 | The system shall display the repository permissions the CodeAudit GitHub App requests or holds. | Implemented, tests pass |
| FR3.8 | The system shall allow the user to authorize the CodeAudit GitHub App and link the installation to their account. | Implemented, tests pass (GitHub API mocked) |
| FR3.9 | The system shall display the connected GitHub account or organization and the number of accessible repositories. | Implemented, tests pass (GitHub API mocked). Since M6 Phase 2A, a connection whose repository list failed at install shows "Repository count unknown. Use Refresh." (Sequence 3.14) |
| FR3.10 | The system shall provide a link to the GitHub installation settings for changing which repositories the App can access. | Implemented, tests pass (GitHub API mocked) |
| FR3.11 | The system shall allow the user to revoke the GitHub authorization after confirming. | Implemented, tests pass (GitHub API mocked) |
| FR3.12 | The system shall display the GitHub repositories accessible through the installation. | Implemented, tests pass (GitHub API mocked) |
| FR3.13 | The system shall allow the user to search the GitHub and local repository lists by name. | Implemented, tests pass |
| FR3.14 | The system shall reload the accessible GitHub repositories on request. | Implemented, tests pass (GitHub API mocked) |
| FR3.15 | The system shall allow the user to start project creation from a GitHub or local repository with it preselected. | Implemented, tests pass |
| FR3.16 | The system shall display the user's local repositories with their current version, upload date, size, Python file count and linked project. | Implemented, tests pass |
| FR3.17 | The system shall allow the user to upload a Python repository as a ZIP archive and name it. | Implemented, tests pass |
| FR3.18 | The system shall display upload progress and then confirm success or state why the archive was rejected. | Implemented, tests pass (Vitest checks the progress value, the success message and the reason since M6 Phase 3B) |
| FR3.19 | The system shall allow the user to upload a new version of an existing local repository. | Implemented, tests pass |
| FR3.20 | The system shall list the versions of each local repository with their upload date, size and the scans that used them. | Implemented, tests pass ("Used by" added in Module 1 Phase 6; before that the scans were not listed) |
| FR3.21 | The system shall allow the user to delete a local repository with all its versions after confirming. | Implemented, tests pass |
| FR3.22 | The system shall display the supported LLM providers (Gemini, OpenAI and Anthropic) with each one's key status and the model CodeAudit uses. | Implemented, tests pass (LLM providers mocked) |
| FR3.23 | The system shall allow the user to add or replace the API key for a supported provider. | Implemented, tests pass (LLM providers mocked) |
| FR3.24 | The system shall allow the user to choose a default provider for fix requests. | Implemented, tests pass (LLM providers mocked) |
| FR3.25 | The system shall allow the user to remove a provider's API key after confirming. | Implemented, tests pass (LLM providers mocked) |
| FR3.26 | The system shall inform the user that finding evidence and bounded code context are sent to the chosen provider under that provider's terms. | Implemented, tests pass |

### Projects (MK4)

Tests: backend test_projects.py; frontend projects.test.tsx.

| Requirement | Description | Result |
| --- | --- | --- |
| FR4.1 | The system shall provide navigation to Projects and Profile and Settings from every logged-in screen, and to a project's Dashboard, Findings, Scans and Settings inside a project. | Implemented, tests pass |
| FR4.2 | The system shall display the user's projects with their source, branch or version, last scan status and number of Open findings. | Implemented, tests pass |
| FR4.3 | The system shall allow the user to start creating a project (MK4.2). | Implemented, tests pass |
| FR4.4 | The system shall allow the user to open a project's Dashboard (MK6.1). | Implemented, tests pass |
| FR4.5 | The system shall allow the user to change a project's name and, for GitHub projects, its branch. | Implemented, tests pass |
| FR4.6 | The system shall allow the user to delete a project after confirming. | Implemented, tests pass |
| FR4.7 | The system shall allow the user to enter a project name. | Implemented, tests pass |
| FR4.8 | The system shall allow the user to choose a GitHub repository or a local repository as the source. | Implemented, tests pass |
| FR4.9 | The system shall allow the user to select one accessible GitHub repository. | Implemented, tests pass |
| FR4.10 | The system shall list the branches of the selected repository and allow the user to choose one. | Implemented, tests pass |
| FR4.11 | The system shall allow the user to select one of their local repositories. | Implemented, tests pass |
| FR4.12 | The system shall create the project with default analysis rules, quality thresholds and exclusions. | Implemented, tests pass |

### Project Settings (MK5)

Tests: backend test_projects.py; frontend projects.test.tsx.

| Requirement | Description | Result |
| --- | --- | --- |
| FR5.1 | The system shall allow the user to add an architectural layer or component with a name and description. | Implemented, tests pass |
| FR5.2 | The system shall allow the user to edit the name and description of a layer or component, or remove it. | Implemented, tests pass |
| FR5.3 | The system shall display the project's folder structure for choosing paths. | Implemented, tests pass |
| FR5.4 | The system shall allow the user to map each layer to one or more repository paths. | Implemented, tests pass |
| FR5.5 | The system shall allow the user to mark which dependency directions between layers are permitted. | Implemented, tests pass |
| FR5.6 | The system shall validate and save the architecture configuration. | Implemented, tests pass |
| FR5.7 | The system shall display the analysis rules grouped by analyser with ID, description and default severity. | Implemented, tests pass |
| FR5.8 | The system shall allow the user to search rules by ID or name. | Implemented, tests pass |
| FR5.9 | The system shall allow the user to enable or disable individual rules. | Implemented, tests pass |
| FR5.10 | The system shall allow the user to enable or disable a whole analyser for the project. | Implemented, tests pass |
| FR5.11 | The system shall allow the user to override a rule's default severity. | Implemented, tests pass |
| FR5.12 | The system shall allow the user to restore the default rule configuration. | Implemented, tests pass |
| FR5.13 | The system shall allow the user to set the maximum length of functions, classes and modules. | Implemented, tests pass |
| FR5.14 | The system shall allow the user to set the maximum nesting depth. | Implemented, tests pass |
| FR5.15 | The system shall allow the user to set the maximum cyclomatic complexity. | Implemented, tests pass |
| FR5.16 | The system shall allow the user to set the minimum size of a block reported as duplicated. | Implemented, tests pass |
| FR5.17 | The system shall allow the user to choose which code elements must have docstrings. | Implemented, tests pass |
| FR5.18 | The system shall allow the user to restore the default thresholds. | Implemented, tests pass |
| FR5.19 | The system shall allow the user to exclude files and directories using paths or glob patterns. | Implemented, tests pass |
| FR5.20 | The system shall allow the user to remove an exclusion. | Implemented, tests pass |
| FR5.21 | The system shall apply default exclusions to every new project. | Implemented, tests pass |
| FR5.22 | The system shall allow the user to enable or disable publishing eligible findings as GitHub Pull Request comments. | Implemented, tests pass |

### Project Dashboard and Start Scan (MK6)

Tests: backend test_scans.py, test_diff_scans.py, test_findings.py; frontend scans.test.tsx.

| Requirement | Description | Result |
| --- | --- | --- |
| FR6.1 | The system shall display the project's name, source and branch or current version. | Implemented, tests pass |
| FR6.2 | The system shall display the number, type, revision, date and status of the latest scan. | Implemented, tests pass |
| FR6.3 | The system shall display the number of Open findings at each severity. | Implemented, tests pass |
| FR6.4 | The system shall display the number of Open findings from each analyser. | Implemented, tests pass |
| FR6.5 | The system shall display the new and fixed findings since the previous applicable scan. | Implemented, tests pass |
| FR6.6 | The system shall display the most recent scans with a link to the full scan history (MK7.2). | Implemented, tests pass |
| FR6.7 | The system shall allow the user to open Start Scan (MK6.2). | Implemented, tests pass |
| FR6.8 | The system shall allow the user to open the latest scan's findings (MK8.1). | Implemented, tests pass |
| FR6.9 | The system shall allow the user to choose a full or a diff-aware scan. | Implemented, tests pass |
| FR6.10 | The system shall allow the user to manually start a full scan of the branch head or the current local version. | Implemented, tests pass |
| FR6.11 | The system shall list the repository's open Pull Requests whose base is the project's branch and allow the user to select one. | Implemented, tests pass (GitHub API mocked) |
| FR6.12 | The system shall allow the user to select a base and head branch or commit to compare. | Implemented, tests pass (GitHub API mocked) |
| FR6.13 | The system shall allow the user to start a diff-aware scan for the selected Pull Request or revisions. | Implemented, tests pass (GitHub API mocked) |
| FR6.14 | The system shall allow the user to choose one or more of the project's enabled analysers to run. | Implemented, tests pass |

### Findings (MK8)

Tests: backend test_findings.py; frontend findings.test.tsx.

| Requirement | Description | Result |
| --- | --- | --- |
| FR8.1 | The system shall display the findings of the selected scan with severity, category, rule or class, file and line, source, status and, for ML findings, confidence. | Implemented, tests pass |
| FR8.2 | The system shall allow the user to view the findings of any completed scan. | Implemented, tests pass |
| FR8.3 | The system shall allow the user to filter findings by severity, category, file, analysis source and status. | Implemented, tests pass |
| FR8.4 | The system shall allow the user to sort findings by any column. | Implemented, tests pass |
| FR8.5 | The system shall allow the user to select multiple findings. | Implemented, tests pass |
| FR8.6 | The system shall allow the user to mark one or more Open findings as Ignored. | Implemented, tests pass |
| FR8.7 | The system shall allow the user to reopen an Ignored finding as Open. | Implemented, tests pass |
| FR8.8 | The system shall allow the user to request LLM-assisted fixes for selected findings. | Implemented, tests pass |
| FR8.9 | The system shall allow the user to export the findings, a code-quality report, an architecture-conformance report or the scan summary. | Implemented, tests pass |
| FR8.10 | The system shall allow the user to export in CSV or JSON. | Implemented, tests pass |
| FR8.11 | The system shall deliver the export as a downloadable file. | Implemented, tests pass |
| FR8.12 | The system shall display a finding's location, code snippet and source-specific evidence. | Implemented, tests pass |
| FR8.13 | The system shall show a finding reported by several analysers once, listing every contributing analyser. | Implemented, tests pass |
| FR8.14 | The system shall display when a finding was first reported and which scan fixed it. | Implemented, tests pass |
| FR8.15 | The system shall allow the user to choose which configured LLM provider generates the requested fixes. | Implemented, tests pass |

### AI Fixes and validation (MK9)

Tests: backend test_ai_fixes.py, test_validation.py; frontend fixes.test.tsx.

| Requirement | Description | Result |
| --- | --- | --- |
| FR9.1 | The system shall display the generation status of each requested fix. | Implemented, tests pass (LLM providers mocked) |
| FR9.2 | The system shall show which provider and model generate the fixes and inform the user that only each finding's evidence and bounded code context are sent to it. | Implemented, tests pass (LLM providers mocked) |
| FR9.3 | The system shall show the reason a fix could not be generated and allow the user to retry. | Implemented, tests pass (LLM providers mocked) |
| FR9.4 | The system shall display each suggested fix as a side-by-side diff of the original and changed code. | Implemented, tests pass (LLM providers mocked) |
| FR9.5 | The system shall display the LLM's explanation for each suggested fix. | Implemented, tests pass (LLM providers mocked) |
| FR9.6 | The system shall allow the user to reject a suggested fix and request a new one. | Implemented, tests pass (LLM providers mocked) |
| FR9.7 | The system shall allow the user to select one or more suggested fixes for validation. | Implemented, tests pass |
| FR9.8 | The system shall allow the user to submit the selected fixes for validation together. | Implemented, tests pass |
| FR9.9 | The system shall display the progress of the validation run. | Implemented, tests pass |
| FR9.10 | The system shall show for each fix whether its target finding is still reported. | Implemented, tests pass |
| FR9.11 | The system shall list any new findings a fix introduces in the files it changes. | Implemented, tests pass |
| FR9.12 | The system shall mark each fix Passed or Validation Failed and show the reason for a failure. | Implemented, tests pass |
| FR9.13 | The system shall allow the user to approve passed fixes for delivery. | Implemented, tests pass |
| FR9.14 | The system shall display the approved fixes and the files they change before delivery. | Implemented, tests pass |
| FR9.15 | The system shall allow the user to edit the new branch name and Pull Request title. | Implemented, tests pass (GitHub API mocked) |
| FR9.16 | The system shall deliver the approved fixes of a GitHub project as a Pull Request. | Implemented, tests pass (GitHub API mocked) |
| FR9.17 | The system shall display the created Pull Request's number and a link to it. | Implemented, tests pass (GitHub API mocked) |
| FR9.18 | The system shall deliver the approved fixes of a local project as a downloadable patch file. | Implemented, tests pass |
| FR9.19 | The system shall display how to apply the downloaded patch. | Implemented, tests pass |

### Repository Integration (M6)

Tests: backend test_github.py, test_diff_scans.py, test_archives.py, test_scans.py, test_m6_cross_account.py.

SEC-1 on the M6 routes (Phase 1A, 17 Dec 2026): `tests/integration/test_m6_cross_account.py` (40 cases, local and database storage) shows a second account gets no access to another user's GitHub connection, repositories, branches, local repositories, versions, uploads, pull requests or folders, including with guessed ids. No leak found. Other modules' endpoints are not part of this sweep. Re-checked on 18 Dec 2026 after M6 Phase 7B: the 14 M6 routes are unchanged and all 40 cases pass; the route-to-test table, with what is SRS (SEC-1), SDS (3.5) and our policy (404), is now in `docs/module6-repository-integration.md`.

SEC-2, SEC-3 and SEC-4 on the M6 GitHub path (Phase 1B, 17 Dec 2026): `tests/integration/test_m6_credentials.py` runs the whole GitHub flow (connect, repositories, refresh, branches, project, folders, pull requests, full and PR scans with a PR review, revoke) and three failures (installation refused, GitHub 500, network error), and finds no App key, client secret, App JWT, installation token, OAuth token or download token in any response, redirect, log line, traceback or table row. One leak was found and fixed: the zipball download token in httpx's request log. `tests/unit/test_config.py` shows production refuses `http://` addresses; `tests/unit/test_committed_credentials.py` finds no real token or private key in committed files. The LLM provider path (M4) is not covered here. Re-checked on 18 Dec 2026 after M6 Phase 7B: GitHub's own error text, which failed writes show since Phase 5B, could have carried a token; `_github_message` now removes the request's token, Bearer values and GitHub-shaped tokens (engineering safeguard, `test_write_error_messages_hold_no_header_or_token`, 3 of 6 cases failed before).

CON-3 and SEC-7 on the M6 paths (Phase 1C, 17 Dec 2026): `tests/integration/test_m6_isolation.py` uploads a hostile repository whose files and tool configuration would each leave a marker if imported, run or loaded, and runs a full scan with the real STATIC tools and a fix validation: no marker appears. Escaping archives are rejected through the API and leave no file anywhere; the snapshot root is inside WORKSPACE_DIR and M5 reads only under it. `tests/architecture/test_m6_boundaries.py` pins the M6 routers to the M6 services. Re-checked on 18 Dec 2026 after M6 Phase 7B: the GitHub snapshot is now covered too (7 cases: a hostile repository from GitHub runs nothing in a full scan with real STATIC; the five escaping entries in a GitHub download are refused and leave no file and no workspace; the GitHub snapshot root is inside WORKSPACE_DIR and M5 reads only under it). No problem found. Not exercised: the ARCHITECTURE, SE_STANDARDS and ML analysers, and M4 delivery.

FR3.7 to FR3.14, FR10.7, FR4.8 to FR4.10 and State 3.25 (Phase 2B, 17 Dec 2026): the docstring of `tests/integration/test_github.py` maps each requirement and each GitHub Connection state transition to its named tests. 14 new cases in that file (permissions match the App declaration, single-use state, settings link for user and organization installations, access changes on the next refresh, only accessible repositories, revoke without a GitHub call, the six State 3.25 transitions including account deletion), one in `test_diff_scans.py` (installation refused while a scan is queued: the scan fails, the connection becomes Invalid, earlier results stay), three cases in `test_projects.py` (only accessible repositories; Invalid and revoked connections refused), and one Vitest (default branch preselected). No app code changed. Note: a project for an Invalid or revoked connection is refused with "Connect GitHub first.", not "GitHub authorization required."; scans use the second message. Re-checked on 18 Dec 2026 after M6 Phase 7B: 2 tests added (`test_permissions_are_exactly_those_of_si_1_4` pins the permissions to SRS SI-1.4; `test_state_invalid_removed_on_account_deletion` covers the second account-deletion transition of State 3.25), and the local-list search test is now mapped under FR3.13. No bug found.

FR3.15 to FR3.21, FR10.1, FR10.2 and FR4.11 (Phase 3A, 18 Dec 2026): the docstring of `tests/integration/test_local_repositories.py` maps each requirement and each archive case to its tests. `tests/unit/test_archives.py` keeps the SRS cases (not a ZIP, corrupt, over 50 MB extracted, 501 Python files, no `.py`, path escape) apart from our defensive ones (links, devices, encryption, backslashes, understated headers, and two new ones: more than 20,000 entries, and a compressed upload over 50 MB, which is the SDS `archive_size_bytes` limit and not FR3.17). `tests/integration/test_m6_uploads.py` (18 cases, local and database storage) sends every SRS case through the API and finds no row or stored file left; shows a rejected new version (single file and in parts) leaves no row, part, stored file or temporary folder and keeps scans, findings, fix requests and version 1 usable; checks the FR3.16 list fields; follows a repository through two versions (metadata kept, only the latest archive stored, scans per version); refuses a fix for a finding from before the new version until it is scanned; and deletes every version. No app code changed. Re-checked on 18 Dec 2026 after M6 Phase 7B: 1 test added (`test_version_row_records_the_sds_3_5_6_sizes`: the version row keeps the compressed and extracted sizes apart, as SDS 3.5.6 defines them) and FR3.16's visibility rule mapped to the cross-account tests. The 20,000-entry cap is not in SRS 2.0 or SDS Chapter 3, so it is recorded as an engineering safeguard. No bug found.

FR3.18 and PER-3 (Phase 3B, 18 Dec 2026): four Vitest tests in `LocalReposTab.test.tsx` drive the upload progress callback and show the bar at 25% and 75% (or the version button at "Uploading 50%"), then the success message and the new repository or version, or the exact rejection reason with the previous state kept. `test_per3_validation_starts_within_5_seconds_of_the_final_part` (marker `benchmark`, local and database storage) uploads a 48 MB archive in 4 MB parts and measures from the end of the last part to the start of `inspect_archive`: 0.063 s (local) and 0.316 s (database) against the 5 s limit; validation itself took about 0.02 s. It runs in the normal suite; `pytest -m benchmark -s` prints the times. No app code changed.

REL-3 to REL-6 on GitHub failures (Phase 5B, re-checked 18 Dec 2026): `tests/integration/test_m6_reliability.py` fails GitHub during a scan (snapshot, comparison, authorization, rate limit after the retry) and, since the re-check, during a validation (`test_failed_validation_changes_nothing_earlier`). Each failed job is saved with its stage, reason and finish time, and settings, earlier scans, finding statuses and fix cards stay unchanged; nothing is marked Fixed. A failed scan or validation restarts with the same configuration (REL-5), and with GitHub down local uploads, local scans and findings still work (REL-6, GitHub half only; the LLM half belongs to M4). Safe write retries: `tests/unit/test_github_retry.py` and `tests/integration/test_m6_write_retries.py`.

FR6.11 to FR6.13 and LI-7 (Phase 6A, re-checked 18 Dec 2026): the PR list, the resolved-revision checks and the saved SHAs are tested in `tests/integration/test_diff_scans.py`. Since the re-check, `tests/unit/test_github_pull_list.py` shows open Pull Requests past GitHub's first page of 100 are listed; the 5-page (500) stop is our safeguard.

FR10.5, FR17.8 and FR9.15 to FR9.19 (Phases 6B, 7A, 7B, re-checked 18 Dec 2026): every named test exists (7B's retry-after-timeout case is 5B's `test_pr_open_timeout_where_the_pr_exists_makes_no_second_pr`). Since the re-check, `test_changed_file_without_a_patch_is_analysed_and_skipped_with_a_warning` and `test_skipped_and_posted_findings_in_one_scan` show a changed file whose diff GitHub leaves out (too large, or a pure rename) is analysed but not commented, since no changed line is known (FR17.8), and, by the owner's decision, the scan gets a `PR_COMMENTS_SKIPPED` warning saying why.

M6 Phase 8, end to end (18 Dec 2026): `tests/integration/test_m6_end_to_end.py` chains the M6 contracts with the real GitHub client against fakes. A GitHub project goes from a full scan through fix generation, validation and approval to one Pull Request whose commit's parent is the scanned commit even after the branch moved; only M4 saves the one Delivery, and no workspace is left. A Pull Request scan with modified, added, removed, renamed and excluded files shows the M6 change set driving M7's targets and M5's saved-index update (FR10.5, FR6.13, FR11.4). A validation cancelled by a new version while running still deletes its workspace (FR10.8). Open for M4: that cancelled validation is then saved as Completed over the cancellation (approval is still refused). The eight-event matrix and the contract inventory are in `docs/module6-repository-integration.md`. Every GitHub behaviour is verified against fakes only, not live GitHub.

| Requirement | Description | Result |
| --- | --- | --- |
| FR10.1 | The system shall check, extract and register an uploaded ZIP archive in isolated storage. | Implemented, tests pass (GitHub API mocked) |
| FR10.2 | The system shall reject an unsupported or unsafe archive, delete it and report the reason. | Implemented, tests pass (GitHub API mocked) |
| FR10.3 | The system shall retrieve an authorized GitHub repository at the selected commit into an isolated temporary workspace. | Implemented, tests pass (GitHub API mocked) |
| FR10.4 | The system shall prepare an isolated temporary workspace from the latest uploaded version of a local project. | Implemented, tests pass (GitHub API mocked) |
| FR10.5 | The system shall determine the added, modified, deleted and renamed files between the selected revisions of a GitHub project. | Implemented, tests pass (GitHub API mocked) |
| FR10.6 | The system shall handle GitHub rate limits and temporary failures, and fail the operation with the reason if it cannot complete within the execution limit. | Implemented, tests pass (GitHub API mocked) |
| FR10.7 | The system shall mark the GitHub connection invalid when GitHub rejects the installation. | Implemented, tests pass (GitHub API mocked) |
| FR10.8 | The system shall delete a job's workspace when its scan or fix workflow ends, whatever the outcome. | Implemented, tests pass (GitHub API mocked): scans on every outcome, validations, and since 18 Dec 2026 fix generation completed and stopped by an error (`test_m6_workspaces.py`). An indexing error in fix generation now marks the cards Failed with a reason (E9.3), and the workspace is still deleted |

### Repository Parser and Indexer (M5)

Tests: backend test_analysers.py, test_diff_scans.py, test_scans.py.

| Requirement | Description | Result |
| --- | --- | --- |
| FR11.1 | The system shall discover and parse the Python files of a snapshot, skipping excluded paths, without executing repository code. | Implemented, tests pass |
| FR11.2 | The system shall record each file's modules, classes, functions, methods, symbols, imports and source locations, and the module dependency graph, in the shared Repository Index. | Implemented, tests pass |
| FR11.3 | The system shall record files that cannot be parsed and continue indexing the other files. | Implemented, tests pass. Since 16 Dec 2026 files are parsed with the Python 3.12 grammar (OE-10), so syntax newer than 3.12 is recorded as a parse failure (SRS Table 2.22; `tests/unit/test_index_grammar.py`) |
| FR11.4 | The system shall update only the affected index entries for a diff-aware scan while keeping repository-wide context. | Implemented, tests pass (16 Dec 2026, issue 31). A full scan saves the index entries and dependency graph as JSON in Repository Storage with its revision and exclusions hash (SDS 3.5, 3.5.8). A diff-aware scan whose base revision and exclusions match reuses the unchanged entries and re-indexes only changed files (and any file whose content hash differs); deleted and renamed-away entries are dropped; otherwise it builds in full. Every file is still parsed, so analysers keep the whole repository as context. `tests/unit/test_saved_index.py`, `tests/integration/test_saved_index.py` |
| FR11.5 | The system shall make the completed Repository Index available to all analysers of the scan. | Implemented, tests pass |

### Analysis Orchestrator (M7)

Tests: backend test_scans.py.

| Requirement | Description | Result |
| --- | --- | --- |
| FR12.1 | The system shall queue full and diff-aware scan jobs, with their selected analysers, on a worker separate from the API process. | Implemented, tests pass |
| FR12.2 | The system shall queue fix-validation jobs on the same worker. | Implemented, tests pass |
| FR12.3 | The system shall determine a job's target files from the project configuration and exclusions, and reject repositories over the size limit. | Implemented, tests pass (`tests/unit/test_targets.py`; since 18 Dec 2026 also a repository exactly at both limits is accepted) |
| FR12.4 | The system shall run the analysis modules selected for the scan from those enabled for the project. | Implemented, tests pass |
| FR12.5 | The system shall record each analyser's status and duration. | Implemented, tests pass |
| FR12.6 | The system shall record an analyser failure separately from findings and allow the other analysers to complete. | Implemented, tests pass |
| FR12.7 | The system shall stop and fail a job that exceeds the execution limit. | Implemented, tests pass |
| FR12.8 | The system shall pass the collected findings, with the analysers and files covered, to the Results Aggregator. | Implemented, tests pass |

### Static Analysis Engine (M8)

Tests: backend test_analysers.py, test_static_engine.py (each review edge case) and
test_static_pipeline.py (the real analyser through indexing, the orchestrator and the
aggregator). Accuracy and performance: see docs/module8-static-analysis.md.

| Requirement | Description | Result |
| --- | --- | --- |
| BO-3 | At least 80% recall and at most 10% false positives on labelled cases. | **Not Met.** Final run, 13 Dec 2026, on the fresh held-out split v2 (484 files, 10 positives and 10 look-alikes per rule, frozen before the run, Python 3.12.3): overall recall 95.45% (231/242) and false-positive rate 0.11% (12/11,374) both meet the targets, but CA-BUG-008 (5/10, 50%) and CA-REL-003 (7/10, 70%) are below the recall target. Look-alike FPR is 3.33% overall, with CA-SEC-004 at 30% and CA-SEC-007 at 20%. Owner decision (13 Dec 2026): stays Not Met until the CA-REL-003 gap is fixed and re-tested on a new held-out split. Phase 12 correction: CA-REL-003 unassigned resources, CA-SEC-004 placeholders, CA-SEC-002 constant composition and CA-SEC-007 identifier words are fixed with new tests, but not yet measured on a new held-out split (v2 is spent). One label corrected after the run (`rel005_p03.py`): recall 232/243, FPR 11/11,373, conclusion unchanged. See report section 9. CA-BUG-008 expansion (13 Dec 2026): an AST definite-assignment check covers `+=` on an unbound name, `match` cases, loops and try/except/finally paths (`tests/unit/test_static_bug008.py`, 52 tests); not yet measured on a new held-out split. See `docs/module8-bo3-report.md` |
| PER-5 | 300 files, all four analysers, within 10 minutes on the OE-6 worker. | **Not Met.** Development run 13 Dec 2026 (`pipeline/results/per5_development.json`): 300 files in 15.1 s wall clock on Python 3.12.3, 3 of 4 analysers (ML skipped, no trained model), not on the OE-6 worker; acceptance mode exits 1. Still needed: `pipeline.bench_static --acceptance --environment "OE-6 worker <id>"` on the worker with the ML model installed |
| FR13.1 | The system shall analyse Python source with the supported static tools and CodeAudit's own rules, without executing it. | Implemented, tests pass |
| FR13.2 | The system shall detect unsafe code execution, command and SQL injection patterns, hardcoded secrets and insecure randomness. | Implemented, tests pass |
| FR13.3 | The system shall detect statically provable API, function, symbol, variable, type, argument, return-path and control-flow defects. | Implemented, tests pass |
| FR13.4 | The system shall detect swallowed or bare exceptions, resource-management issues and mutable default arguments. | Implemented, tests pass |
| FR13.5 | The system shall report each static finding with its rule ID, severity, location and evidence. | Implemented, tests pass |

### ML Defect Classifier (M9)

Tests: backend test_ml.py.

| Requirement | Description | Result |
| --- | --- | --- |
| FR14.1 | The system shall use only the validated GraphCodeBERT model exported by the AI-Defect Dataset and Evaluation Pipeline. | Implemented, tests pass (classifier switched off: no trained model) |
| FR14.2 | The system shall prepare each bounded function and its docstring as token and data-flow input using the same preprocessing as in training. | Implemented, tests pass (classifier switched off: no trained model) |
| FR14.3 | The system shall classify each function into the predefined semantic defect categories of the trained model. | Implemented, tests pass (classifier switched off: no trained model) |
| FR14.4 | The system shall report an ML finding with its category, confidence, location and evidence when the confidence meets the validated threshold. | Implemented, tests pass (classifier switched off: no trained model) |
| FR14.5 | The system shall not report a prediction whose confidence is below the threshold or whose category is the no-defect class. | Implemented, tests pass (classifier switched off: no trained model) |

### Architecture Conformance Checker (M11)

Tests: backend test_analysers.py.

| Requirement | Description | Result |
| --- | --- | --- |
| FR15.1 | The system shall skip layer-direction checks when the project has no mapped layers, still check module dependency cycles if the cycle rule is enabled, and record why. | Implemented, tests pass |
| FR15.2 | The system shall map indexed modules to the configured layers using their paths. | Implemented, tests pass |
| FR15.3 | The system shall detect dependencies that break the permitted dependency directions between layers. | Implemented, tests pass |
| FR15.4 | The system shall detect dependency cycles between repository modules or between configured layers. | Implemented, tests pass |
| FR15.5 | The system shall report each architecture finding with the violated rule, the modules and layers involved, the dependency evidence and the location. | Implemented, tests pass |

### SE Standards Checker (M12)

Tests: backend test_analysers.py.

| Requirement | Description | Result |
| --- | --- | --- |
| FR16.1 | The system shall detect functions, classes and modules that exceed the configured size, nesting-depth or cyclomatic-complexity thresholds. | Implemented, tests pass |
| FR16.2 | The system shall detect missing docstrings for the code elements configured to require them. | Implemented, tests pass |
| FR16.3 | The system shall detect duplicated code and configured dead or unused code patterns. | Implemented, tests pass |
| FR16.4 | The system shall detect naming, PEP 8 and configured Python coding-convention violations. | Implemented, tests pass |
| FR16.5 | The system shall report each SE finding with the measurement, threshold, rule, location and evidence. | Implemented, tests pass |

### Results Aggregator (M13)

Tests: backend test_scans.py, test_findings.py, test_diff_scans.py.

| Requirement | Description | Result |
| --- | --- | --- |
| FR17.1 | The system shall normalise all analyser findings into a common format, apply severity overrides, and provide them to the Dashboard, GitHub reporting and fix workflows. | Implemented, tests pass |
| FR17.2 | The system shall merge equivalent findings while keeping each contributing analyser's evidence. | Implemented, tests pass |
| FR17.3 | The system shall give each finding a stable identity that persists across scans. | Implemented, tests pass |
| FR17.4 | The system shall mark an Open finding Fixed when an applicable later scan no longer reports it. | Implemented, tests pass |
| FR17.5 | The system shall reopen a Fixed finding as Open if a later scan reports it again. | Implemented, tests pass |
| FR17.6 | The system shall generate a per-scan summary, including changes from the previous applicable scan. | Implemented, tests pass |
| FR17.7 | The system shall generate CSV and JSON exports of findings, code-quality reports, architecture-conformance reports, and scan summaries. | Implemented, tests pass |
| FR17.8 | The system shall publish eligible findings as comments on the scanned Pull Request when reporting is enabled. | Implemented, tests pass (GitHub API mocked) |
| FR17.9 | The system shall record a failed comment publication as a scan warning without changing the findings. | Implemented, tests pass (GitHub API mocked) |

### LLM-Assisted Fix and Validation (M4)

Tests: backend test_ai_fixes.py, test_validation.py.

| Requirement | Description | Result |
| --- | --- | --- |
| FR18.1 | The system shall send each selected finding's evidence and bounded code context to the provider the user selected, using the user's API key, to generate a fix. | Implemented, tests pass (LLM providers mocked) |
| FR18.2 | The system shall store each usable suggestion and record its token usage and request metrics. | Implemented, tests pass (LLM providers mocked) |
| FR18.3 | The system shall retry temporary LLM provider failures, such as timeouts or rate limits, once before reporting the fix as failed. | Implemented, tests pass (LLM providers mocked) |
| FR18.4 | The system shall apply the selected fixes together in an isolated temporary copy of the scanned revision. | Implemented, tests pass |
| FR18.5 | The system shall re-run the relevant analysers on the changed files without executing code and mark each fix Passed or Validation Failed. | Implemented, tests pass |
| FR18.6 | The system shall submit approved and validated fixes of a GitHub project as a Pull Request on a new branch. | Implemented, tests pass (GitHub API mocked) |
| FR18.7 | The system shall generate the approved fixes of a local project as a unified diff patch. | Implemented, tests pass |
| FR18.8 | The system shall verify a submitted API key with its provider and store it encrypted only if the check succeeds. | Implemented, tests pass (LLM providers mocked) |
| FR18.9 | The system shall mark a stored provider key Invalid when the provider rejects its authentication credentials and report the reason. | Implemented, tests pass (LLM providers mocked) |

### Offline AI-Defect Dataset and Evaluation Pipeline (M10)

Tests: backend test_ml.py.

| Requirement | Description | Result |
| --- | --- | --- |
| FR19.1 | The offline pipeline shall generate or collect Python samples for the predefined semantic defect categories from selected benchmark tasks, LLM-generated solutions and controlled mutation. | Partial (input format and filtering; sample generation is manual) |
| FR19.2 | The offline pipeline shall run available benchmark tests in an isolated environment with no network access and assign candidate labels from provenance and annotation. | Partial (documented manual step, not scripted) |
| FR19.3 | The offline pipeline shall support manual verification of labels, measure agreement when several annotators label the same samples, and remove duplicates and near-duplicates. | Implemented, tests pass |
| FR19.4 | The offline pipeline shall split the samples into training, validation and held-out test sets by task. | Implemented, tests pass |
| FR19.5 | The offline pipeline shall fine-tune and calibrate GraphCodeBERT using the same tokenizer and data-flow preprocessing as the runtime classifier. | Implemented, tests pass (smoke-tested on a tiny model; no real training run) |
| FR19.6 | The offline pipeline shall export the model, label map, threshold, tokenizer and preprocessing version, and required metadata. | Implemented, tests pass (smoke-tested on a tiny model; no real training run) |
| FR19.7 | The offline pipeline shall report per-category precision, recall, F1-score and false positives on the held-out test set, and compare the classifier with the selected rule-based and general-purpose LLM baselines. | Implemented, tests pass |
| FR19.8 | The offline pipeline shall compare the token usage of fixes using bounded CodeAudit context with a larger-context baseline, such as whole-file context. | Not implemented |
| FR19.9 | The offline pipeline shall measure recall and false-positive rate of the Static Analysis Engine, Architecture Conformance Checker and SE Standards Checker on labelled defective and non-defective cases, and report the fix re-check pass rate. | Not implemented |

### Cross-module security and reliability (SEC-1 to SEC-4, SEC-7, CON-3, REL-6)

Added on 18 Dec 2026 to close the gaps the Module 6 re-checks left for other modules. Each test
file's docstring quotes the SRS 2.0 and SDS clauses and maps each route or check to its test.
"Requirement" below means SRS 2.0 or SDS; "safeguard" means our own engineering choice.

**SEC-1 on the project, scan, finding, fix, validation and delivery routes.**
`tests/integration/test_cross_account.py` (7 tests). Requirement: SRS SEC-1 ("0 successful
cross-account accesses") and SDS 3.5 (every query restricted through the owner link). A second
account tries all 28 routes under `/api/projects/{id}` (project, settings, scan options, scans,
dashboard, findings, status change, exports, fixes, regenerate, reject, validations, approve,
branch check, deliveries, patch download) with the owner's project id and with guessed ids 1 to
5: every one answers 404 (our policy, so ids aren't confirmed). It also uses its own project id
with the owner's finding, fix, validation and delivery ids: 404, except a fix request for the
owner's findings, which answers 422 exactly as for unknown ids. Provider keys, running jobs,
account deletion and building a project on the owner's local repository are covered too. After
each test the owner's data, read back through the owner's session (13 views including the
patch and an export), is unchanged. No leak found. Removing the project check from
`owned_suggestion` makes the test fail. With `test_m6_cross_account.py` this covers every API
route that takes a user resource.

**SEC-2 to SEC-4 on passwords, LLM keys and the LLM provider path (M1, M4).**
`tests/integration/test_llm_credentials.py` (1 flow test), `tests/unit/test_llm_key_removal.py`
(22 cases), 3 new cases in `tests/unit/test_config.py`. The flow runs register, login,
password change, reset, keys for Gemini, OpenAI and Anthropic, and fix generation through the
real adapters (fake provider servers), with each provider answering success, 400, two
temporary errors, two rate limits, a used-up quota and a rejected key, and echoing the key in
every error message. It then searches every response, log line, traceback and table row for
the three passwords, the three keys and the Fernet key.

- Requirement (SRS SEC-3, SDS 3.5): passwords stored as Argon2 hashes, keys as Fernet tokens
  that decrypt to the saved keys; no password, key or Fernet key in any table or log. Passed.
- Requirement (SRS SEC-4): no key returned to the browser. **Found and fixed:** a provider's own
  error text, shown as the fix card's reason and saved in `llm_requests.error_message`, kept
  anything the provider echoed, including the key (the flow test failed). `without_key()` in
  `app/persistence/llm/base.py` now removes the request's key and any key-shaped value
  (`AIza...`, `sk-...`, a value after "Bearer") in the httpx adapters (`http.error_message`)
  and the Anthropic adapter (`_translate`). No provider is known to echo a key on these
  statuses (OpenAI does on a 401, already handled), so this is a safeguard; the reasons are
  still shown, without the key.
- Requirement (SRS SEC-2, CI-2): LLM traffic only over HTTPS. **Fixed:** production settings
  checked GitHub and browser addresses but not `GEMINI_API_URL`, `OPENAI_API_URL` and
  `ANTHROPIC_API_URL`; they now must start with `https://` too (`config.py`). The defaults were
  already `https://`, so this only matters if someone overrides them. TLS versions come from the
  hosts.

**CON-3 and SEC-7 on the ARCHITECTURE, SE_STANDARDS and ML analysers and M4 delivery.**
`tests/integration/test_analyser_isolation.py` (3 tests). Requirement: SRS CON-3 (no repository
code or tool configuration executed or loaded), SEC-7, FR18.5; SDS 3.5 (per-job workspaces).
The M6 hostile repository, plus pycodestyle, Vulture and Radon configuration that would hide
findings if loaded, goes through a full scan with the real STATIC, ARCHITECTURE and
SE_STANDARDS analysers and the ML analyser, and through patch and Pull Request delivery. No
marker appears; the architecture, PEP 8, unused-code and complexity findings are still reported
(so the repository's configuration was not used); no file appears outside the configured
workspace, storage and temporary folders, and no source is left in the workspace. ML runs its
real preprocessing on the repository's functions with a scoring stub in place of the trained
model, because PyTorch is an optional install not present in CI; the model is CodeAudit's own
export and only receives token ids. No problem found.

**REL-6 for LLM providers (M4).** `tests/integration/test_llm_outage.py` (2 cases: connection
refused, no response in time). Requirement: SRS REL-6, OE-8, Table 2.36 (LLM Provider Failure:
retry once, fail the fix with the reason, record metrics; "Scans and findings unaffected"),
FR18.3 and REL-5. Every provider goes down at the network level through the real adapters.
Fix generation fails with the reason after one retry, both attempts are recorded, and the keys
stay Verified; replacing a key is refused and the saved key kept. Everything else works and
calls no provider: listing providers, validating a fix generated earlier, patch delivery,
dashboard, findings, status change, export, settings, a new scan, the profile and a new upload
version. When the providers are back, a new fix is generated. No problem found.

## Known gaps

- **FR19.1 / FR19.2 (partial).** The pipeline takes candidate samples as a JSONL file and filters
  them to the label map; generating or collecting samples and running benchmark tests in an
  isolated container are documented manual steps (`docs/ml-classifier.md`), not scripts.
- **FR19.8 / FR19.9 (not implemented).** The token-usage comparison against whole-file context
  and the recall/false-positive measurement of the rule-based analysers are evaluation studies
  that are not scripted yet.
- **FR14.x.** Implemented and tested, but switched off in production until a trained model is
  exported (BO-1 cannot be measured before then).. Re-checked 18 Dec 2026: the single-request path (archives up to 4 MB, new repository and new version) is now timed too (`test_per3_single_request_upload_starts_validation_within_5_seconds`, start within 0.03 to 0.05 s on both backends) |
