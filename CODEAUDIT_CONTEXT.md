# CODEAUDIT_CONTEXT

The working context for CodeAudit development. Read it before each task and update it after.
Detailed requirements stay in their source documents; this file points to them.

## A. Project overview

- **Project:** CodeAudit, static analysis and LLM-assisted remediation for Python repositories
  (FYP FA23-BSE-(035,018)).
- **Objective:** analyse a GitHub or uploaded Python repository with four analysers (static,
  ML, architecture, SE standards), consolidate the findings, and fix selected findings with the
  user's own LLM key, re-checked before delivery as a PR or patch. Repository code is never run.
- **Phase:** implementation hardening. Milestones M0 to M12 of the build plan are merged (PRs
  #1 to #16). Work now closes gaps against SRS 2.0, mainly non-functional requirements.
- **Out of scope (SRS):** languages other than Python, executing repository code, GitHub
  webhooks or automatic scans (CI-7, LI-8), GitHub Enterprise, GitLab and Bitbucket (OE-7),
  mobile layouts (OE-2).

## B. Requirement and document authority

| Priority | Document | Where |
| --- | --- | --- |
| 1 | SRS 2.0 | outside the repo (session copy); FR1.1 to FR19.9, REL, USE, PER, SEC, UI, SI, CI, OE |
| 2 | SDS, Chapter 3 | outside the repo (session copy) |
| 3 | Build plan (M0 to M12) | Claude Doc "CodeAudit plan" |
| 4 | Screen mockups MK1 to MK9.2 | `docs/design/mockups/` |
| 5 | Code, schema, tests | this repository |

**Conflicts and decisions**

| Topic | SRS says | Implementation | Status |
| --- | --- | --- | --- |
| Hosting (OE-3, OE-4) | API, worker, Postgres 17 and Redis 8 on Railway | Frontend and API as Vercel services; Neon Postgres and Upstash Redis from Vercel Storage; worker planned on Railway | Owner's choice, recorded in the deployment PRs. Neon and Upstash versions not yet checked against PG 17 and Redis 8 |
| ML preprocessing (SI-5) | Tokenizer plus tree-sitter data-flow preprocessing | Python `ast` and `tokenize` build the same data-flow edges (`app/ml/preprocess.py`) | Documented in `docs/ml-classifier.md`; no extra native dependency |
| Tool versions (SI-6) | Pinned in the backend dependency file | `pyproject.toml` gives minimums; `uv.lock` pins exact versions | Treated as satisfied by the lockfile |

**Unresolved questions:** none open.

## C. Verified technology stack

Checked against the code on `main` (commit `59853d2`).

- **Frontend:** React 19, Vite, TypeScript, React Router 7, Axios, Vitest and Testing Library,
  oxlint.
- **Backend:** Python 3.12, FastAPI, Pydantic settings, SQLAlchemy 2, Alembic (8 migrations),
  psycopg 3, argon2-cffi for password hashing, `cryptography` Fernet for stored secrets, httpx.
- **Auth:** opaque session token in an HttpOnly, SameSite=Lax cookie (Secure in production),
  stored hashed server-side; account lockout after 5 failures for 15 minutes.
- **Queue:** Celery 5 on Redis; jobs run inline in tests.
- **Analysis tools:** Bandit, detect-secrets, Pylint, mypy, pycodestyle, Radon, Vulture, NetworkX,
  plus custom AST rules. Tools run as `python -I -m` subprocesses with a minimal environment,
  empty config files and a timeout (`app/analysis/tools.py`).
- **ML:** optional `ml` extra (PyTorch, Transformers), GraphCodeBERT. No trained model yet.
- **LLM providers:** Gemini, OpenAI, Anthropic over HTTPS, through `app/llm/base.py`.
- **Deployment:** Vercel project `codeaudit` (services `frontend` and `backend`), Neon,
  Upstash, live at <https://codeaudit-seven.vercel.app>. Worker not deployed.
- **Testing:** pytest against real PostgreSQL, Vitest, ruff, oxlint, `tsc` in GitHub Actions.

## D. Architecture overview

Modular monolith. One backend codebase serves the API and the worker.

- `frontend/src`: `pages/` (one folder per screen group), `components/`, `api/` (one client
  per resource), `auth/`, `theme/`.
- `backend/app/api/routes`: HTTP layer (auth, me, projects, local_repositories, uploads, github,
  scans, findings, ai, health). Ownership checks in `api/deps.py` and services.
- `backend/app/services`: business logic for projects, scans, validations and so on.
- `backend/app/analysis`: `snapshot.py` (repository acquisition), `index.py` (RepositoryIndex),
  `orchestrator.py`, `analysers/` (static, ml, architecture, standards), `aggregator.py`,
  `pr_comments.py`.
- `backend/app/fixes`: bounded context, prompt, generator, edit application, validator.
- `backend/app/worker`: Celery app and tasks (scan, fix generation, validation).
- **Scan flow:** API creates a Queued scan, then the worker takes a snapshot into a temporary
  workspace, builds the index, runs the selected analysers with bounded concurrency, and the
  aggregator matches findings to earlier scans and persists them. Statuses: Queued, Running,
  Completed, Completed with Warnings, Failed.
- **Fix flow:** the user selects up to 10 findings, the worker builds bounded context and calls
  the user's provider, suggestions are reviewed, selected fixes are validated in a scratch copy
  by re-running the analysers, then delivered as a GitHub PR or a patch.

## E. Module implementation status

"Verified" here means automated tests exercise the module and pass in CI. Nothing has been
verified end to end in production, because the worker isn't deployed.

| Module | Status | Implemented | Missing | Verification |
| --- | --- | --- | --- | --- |
| M1 Authentication/Profile | Implemented | Register, login, lockout, reset, profile, password, theme, account deletion, GitHub, local repos, AI keys | FR3.6 deletion check misses fix, validation and PR jobs; FR3.20 "Used by" scans; reset email not confirmed live; GitHub App not registered (see P) | test_auth, test_profile, test_local_repositories, App.test |
| M2 Project Configuration | Verified | Projects, layers, mappings, dependency rules, rules, severities, thresholds, exclusions, PR comments | None known | test_projects, projects.test |
| M3 Analysis Dashboard | Verified | Dashboard, scans, history, findings, filters, details, ignore, exports | UI-6 toasts, UI-7 Esc on two dialogs, UI-9 text separation | test_findings, test_scans, frontend tests |
| M4 LLM Fix/Validation | Verified (fakes) | Generation, review, overlap checks, isolated validation, combined validation, PR and patch delivery | Not run against live providers or GitHub | test_ai_fixes, test_validation |
| M5 Parser/Indexer | Verified | Discovery, exclusions, AST index, imports, parse errors, incremental update | None known | test_analysers, test_diff_scans |
| M6 Repository Integration | Verified (fakes) | ZIP validation, uploads in parts, GitHub snapshots, compare, diff-aware scans | GitHub App not registered | test_archives, test_github, test_diff_scans |
| M7 Scan Orchestrator | Verified | Lifecycle, bounded concurrency, per-analyser status, time limit, stale-job expiry | Worker not deployed | test_scans |
| M8 Static Analysis | Verified | Security, correctness and reliability rules and tools | BO-3 recall not measured | test_analysers |
| M9 ML Classifier | Implemented | Preprocessing, batching, confidence threshold, findings | No trained model; off in production | test_ml (fake predictor) |
| M10 Dataset/Evaluation | In Progress | Dataset filtering, splits, training, metrics, export | FR19.1 and FR19.2 partial, FR19.8 and FR19.9 not started | test_ml |
| M11 Architecture Checker | Verified | Layer rules, cycles, mappings | BO-4 not measured | test_analysers |
| M12 SE Standards Checker | Verified | Complexity, size, nesting, args, docstrings, naming, PEP 8, duplication, dead code | BO-5 not measured | test_analysers |
| M13 Results Aggregator | Verified | Normalisation, correlation, identity across scans, statuses, exports | None known | test_findings, test_scans |

## F. Functional requirement tracking

The per-requirement table is in [`docs/test-report.md`](docs/test-report.md) (192 FRs, by
module, with test files). Summary:

- **188 marked implemented in the test report, with automated tests passing in CI.** Module 1
  Phase 1 found two of them incomplete: **FR3.6** (deletion not blocked by fix, validation or PR
  jobs) and **FR3.20** (no "Used by" scans per version). See section P.
- **FR19.1, FR19.2: partial.** Samples come from a JSONL file; collection and benchmark tests
  are manual steps.
- **FR19.8, FR19.9: not started.** Token-usage comparison and rule-based recall/false-positive
  study.
- **FR14.x:** implemented, but no model is deployed, so not verified on real predictions.

## G. Non-functional requirement tracking

| Req | Status | Evidence or gap |
| --- | --- | --- |
| REL-1 95% scans succeed | Not measured | Needs a system-test run on a set of repositories |
| REL-2 analyser failure gives Completed with Warnings | Verified | `test_failed_analyser_gives_warning_and_others_continue` |
| REL-3 failed jobs change nothing | Verified | scan and validation tests |
| REL-4 failure shown within 10 s | Implemented | Recorded with stage and reason; UI polls every 5 s (CI-5) |
| REL-5 retry without re-entering config | Implemented | Start Scan reuses project config |
| REL-6 GitHub/LLM outage isolated | Implemented | Not tested as a dedicated case |
| USE-1 to USE-3 interaction counts | Implemented | Not measured in a usability test |
| USE-4 field errors keep values | Implemented | Form tests |
| USE-5 confirm destructive actions | Implemented | `ConfirmButton` |
| USE-6 same status labels | Implemented | Not audited screen by screen |
| USE-7 contrast, keyboard, not colour alone | Partly | Labels on badges; contrast and full keyboard audit not done |
| USE-8 usability test, 5 users | Not started | Needs real participants |
| PER-1 pages within 2 s | Not measured | |
| PER-2 sort/filter 2,000 findings within 2 s | Not measured | Server-side filtering, no pagination |
| PER-3 archive validation within 5 s | Not measured | Validation runs in the request |
| PER-4 Queued within 5 s | Implemented | Not measured |
| PER-5 300 files, 4 analysers, 10 min | Not measured | |
| PER-6 export 2,000 findings within 5 s | Not measured | |
| SEC-1 no cross-account access | Partly verified | Cross-account tests cover projects and local repositories only, not every endpoint |
| SEC-2 TLS everywhere | Implemented | Vercel HTTPS, `rediss://`, providers over HTTPS |
| SEC-3 secrets unreadable in DB | Implemented | argon2 hashes, Fernet for keys and tokens |
| SEC-4 keys never returned | Implemented | Provider endpoints return only status and the last four characters |
| SEC-5 5 passwords per 15 min | Verified | test_auth lockout tests |
| SEC-6 code only sent on fix request | Implemented | Bounded context in `app/fixes/context.py` |
| SEC-7 repo code can't run | Implemented | Isolated tool subprocesses, empty configs, ZIP checks |
| UI-6 toasts close after 5 s, errors dismissable | Not implemented | `Alert` is inline and static |
| UI-7 Enter submits, Esc closes dialogs | Partly | Esc missing on Request AI Fix dialog and Export popover |
| UI-9 text separate from code | Not implemented | Interface strings are inline in components |

## H. Current development state

- **Last completed task:** M12 project documents (PR #16, merged).
- **Current task:** Module 1 Phase 1 (reconnaissance) done; Phase 2 waits for the go-ahead (branch `baseline-context`).
- **Files being modified:** `CODEAUDIT_CONTEXT.md`.
- **Limitations:** production can't run scans until the worker is deployed; no ML model; GitHub
  App not registered.

## I. Completed work

- M0 to M12 of the build plan (PRs #1 to #16): every module, the Vercel deployment, uploads in
  parts, the reset-link and reset-email fixes, and the project documents.

## J. Remaining work

**Critical**
1. FR3.6: account deletion is allowed while fix generation, validation or PR creation runs
   (data integrity). Module 1 Phase 2.
1. SEC-1: cross-account tests for every endpoint that takes a project, scan, finding, upload,
   suggestion or validation ID.
2. Deploy the worker (backlog, owner's call; needs Railway access).

**High**
3. Measure PER-2, PER-5 and PER-6 with generated data and fix what misses.
4. UI-6 notifications (success closes after 5 s, errors dismissable) and UI-7 Esc on the
   remaining dialogs.
5. REL-6: tests for GitHub or LLM outage leaving other features usable.

**Medium**
6. UI-9: move interface text into message files.
7. USE-7: contrast and keyboard audit of all screens.
8. FR19.8 and FR19.9 evaluation scripts; BO-3 to BO-5 measurement on labelled cases.
9. Train and export the ML model (BO-1), then enable FR14 in production.

**Low**
10. Rate-limit `POST /api/auth/forgot-password` per email and IP (not an SRS requirement;
    prevents email spam).
11. Abandoned upload parts stay until the user's next upload or account deletion.
12. Check Neon and Upstash versions against OE-4.

## K. Known bugs and technical debt

| Bug | Severity | Location | Impact | Proposed fix | Status |
| --- | --- | --- | --- | --- | --- |
| Leftover production test account "deploy-check" with a queued scan | Low | Production database | Clutter; can't delete while queued | Delete once the worker runs | Open |
| Account deletion not blocked by fix, validation or PR jobs | High | `services/accounts.py` | Deletes data under a running job | Check all four job types (FR3.6) | Open, M1 Phase 2 |
| Local version history lacks "Used by" scans | Medium | `api/routes/local_repositories.py`, `LocalReposTab.tsx` | FR3.20 and MK3.3 not met | Add scan numbers per version | Open, M1 Phase 3 |
| Abandoned upload parts kept | Low | `api/routes/uploads.py` | Storage use | Expire parts older than a day | Open |
| No rate limit on forgot-password | Low | `api/routes/auth.py` | Can send many reset emails | Limit per email and IP | Open |

## L. Architecture and implementation decisions

| Decision | Reason | Alternatives | Impact |
| --- | --- | --- | --- |
| Vercel services for frontend and API, worker elsewhere | Owner's hosting choice; Vercel functions can't run Celery | All on Railway (SRS OE-3) | Worker deployed separately |
| Uploads over 4 MB sent in 4 MB parts | Vercel 4.5 MB request limit; keeps the 50 MB limit (FR3.17) | Direct-to-storage uploads | Extra uploads endpoints |
| Migrations on API start under an advisory lock | Vercel has no release step | Manual migrations | `MIGRATE_ON_STARTUP` |
| Archives stored in Postgres (`STORAGE_BACKEND=database`) | API and worker share no disk | Object storage | Simple; fine at 50 MB limits |
| Reset email sent in the request | Vercel may freeze the instance after the response | Background task | Slightly slower request |
| ML preprocessing with `ast` instead of tree-sitter | Same data-flow edges without a native dependency | tree-sitter | Documented deviation from SI-5 |

## M. Testing and verification

- **Commands:** `cd backend && uv run ruff check . && uv run ruff format --check . && uv run pytest`;
  `cd frontend && npm run lint && npm run build && npm test`.
- **Last results:** CI on commit `0c5485d` (merged as `59853d2`): backend, frontend and Vercel
  preview checks passed. Earlier full local run: backend 244 passed, frontend 64 passed.
- **Not run:** live GitHub and LLM tests, the real ML forward-pass test in CI (PyTorch not
  installed), performance measurements, usability test.
- **Environment:** tests need Postgres (`codeaudit_test`) and Redis running locally.

## N. Blockers and external dependencies

| Blocker | Needed from | Status |
| --- | --- | --- |
| Railway worker | Owner: Railway token, network access to `backboard.railway.com` | Backlog |
| Password-reset email check | Owner: try a reset on the live site | Backlog |
| GitHub App registration | Owner: register the App, add `GITHUB_APP_*` | Not started |
| Trained ML model | Labelled dataset and a training run | Not started |

## P. Module 1: Authentication and Profile Management

Phase 1 (reconnaissance) done on 29 Nov 2026. SRS 2.0 sources: §1.7.1 (FE-1 to FE-5),
FR1.1 to FR1.6 and E1.1 to E1.6 (Register, MK1), FR2.1 to FR2.10 and E2.1 to E2.12 (Log In and
recovery, MK2.1 to MK2.3), FR3.1 to FR3.26 and E3.1 to E3.33 (Profile and Settings, MK3.1 to
MK3.4), SEC-1, SEC-3 to SEC-5, SI-1.4, SI-2.2, CI-6.

### P.1 Requirement mapping

| Feature | SRS | Existing implementation | Missing | Acceptance | Phase |
| --- | --- | --- | --- | --- | --- |
| FE-1 Account, auth, recovery, profile, settings, deletion | FR1.1–1.6, FR2.1–2.10, FR3.1–3.6, E1.x, E2.x, E3.1–3.10, SEC-3, SEC-5 | Register, login with 5-failure 15-minute lock, 60-minute idle sessions, single-use 30-minute reset links (new request cancels old ones; reset ends sessions and clears the lock), profile, email change with password, password change, theme and default filters, log out with confirmation, deletion with password and typed DELETE | **FR3.6/E3.8:** deletion is only blocked by running scans, not by fix generation, validation or PR creation; the UI only says so after the password is submitted. Reset email not confirmed live | Each E-event's message and redirect as written; deletion refused while any of the four job types runs | 2 |
| FE-2 GitHub App authorization | FR3.7–3.11, E3.11–3.16, SI-1.4 | Permissions card, authorize redirect with state cookie, callback links the installation, connected card (account, repository count), Manage repository access link, revoke with confirmation, "GitHub authorization required" on rejection | App not registered, so only tested with fakes | Authorize, cancel, revoke and rejection paths behave as E3.12 to E3.16 against the real App | 4 (needs App) |
| FE-3 GitHub and local repository management | FR3.12–3.16, FR3.20, FR3.21, E3.15, E3.17, E3.18, E3.24–3.26 | GitHub list with search, manual refresh keeping the last list on error, Create Project with the repository preselected; local list with current version, date, size, file count, linked project; search; version history; delete with confirmation, blocked when linked | **FR3.20:** version history has no "Used by" column (mockup MK3.3 shows "Scans #1–#2"). Data exists: local scans store `head_revision = "v<n>"` | Each version row lists the scans that used it | 3 |
| FE-4 Local ZIP upload | FR3.17–3.19, E3.19–3.23, SEC-7 | Client checks (.zip, 50 MB), progress bar, 4 MB parts over Vercel's limit, server checks (corrupt, no .py, 50 MB extracted, 500 files, unsafe paths), unique names, new versions cancel unfinished fix work | No cross-user test for upload IDs (they are scoped by a per-user storage prefix) | Rejection reasons as E3.21; another user's upload ID is not found | 3 |
| FE-5 LLM provider credentials | FR3.22–3.26, E3.27–3.33, SI-2.2, SEC-3, SEC-4 | Three providers with fixed models, key test before save, Fernet encryption, only last 4 shown, Retry when unreachable, default only if verified, default moves on removal, data-sharing notice, Invalid state after a later auth failure | None found | Messages and default rules as E3.28 to E3.33 | Verified, no work |

### P.2 Module boundaries (existing code, no new layers needed)

| Logical part | Backend | Frontend |
| --- | --- | --- |
| Account (register, login, recovery, sessions) | `api/routes/auth.py`, `services/sessions.py`, `services/email.py`, `core/security.py` | `pages/auth/*`, `auth/AuthProvider.tsx`, `auth/RequireAuth.tsx` |
| Profile (profile, password, settings, deletion) | `api/routes/me.py`, `services/accounts.py` | `pages/settings/ProfileTab.tsx` |
| GitHub | `api/routes/github.py`, `services/github.py` | `pages/settings/GitHubTab.tsx` |
| Local repositories and uploads | `api/routes/local_repositories.py`, `api/routes/uploads.py`, `services/repositories.py`, `services/archives.py`, `services/storage.py` | `pages/settings/LocalReposTab.tsx`, `api/repositories.ts` |
| Credentials | `api/routes/ai.py` (provider routes), `services/provider_keys.py`, `core/crypto.py`, `llm/*` | `pages/settings/AIProvidersTab.tsx`, `api/ai.ts` |
| Authorization | `api/deps.py` (`current_user`, `owned_project`), per-user queries in services | `RequireAuth`, session-expiry handling in `AuthProvider` |

Module 1 depends on nothing outside it except `services/scans.active_scan` (deletion check) and
`services/fixes.cancel_for_new_version` (FR3.19). Modules 2 to 4 depend on it for the current
user, GitHub connection, local repositories and provider keys.

### P.3 API contracts (existing; keep as they are)

- **Auth:** `POST /api/auth/register`, `POST /api/auth/login`, `POST /api/auth/logout`,
  `POST /api/auth/forgot-password`, `GET /api/auth/reset-password/{token}`,
  `POST /api/auth/reset-password`.
- **Profile:** `GET /api/me`, `PUT /api/me`, `POST /api/me/password`, `PUT /api/me/settings`,
  `POST /api/me/delete`.
- **GitHub:** `GET /api/github/connection`, `DELETE /api/github/connection`,
  `POST /api/github/connect`, `GET /api/github/callback`, `GET /api/github/repositories`,
  `GET /api/github/repositories/{owner}/{repo}/branches`.
- **Local repositories:** `GET /api/local-repositories`, `POST /api/local-repositories`,
  `POST /api/local-repositories/{repo_id}/versions`, `DELETE /api/local-repositories/{repo_id}`,
  `POST /api/uploads`, `PUT /api/uploads/{upload_id}/parts/{number}`.
- **Credentials:** `GET /api/me/llm-providers`, `PUT /api/me/llm-providers/default`,
  `PUT /api/me/llm-providers/{provider}`, `DELETE /api/me/llm-providers/{provider}`.
- Errors use `{code, message, fields?}` from `core/errors.py`. Full schemas:
  `docs/api/reference.md`.
- **Planned change (Phase 3):** `VersionOut` gains `scan_numbers: list[int]` for FR3.20.

### P.4 Implementation plan

| Phase | Work | Requirements | Tests |
| --- | --- | --- | --- |
| 2 | Block account deletion while fix generation, validation or PR creation runs; show the E3.8 message when Delete Account is clicked, before the password step; align the Danger zone text | FR3.6, E3.8 | API tests for each job type; ProfileTab test |
| 3 | Add "Used by" scans to local version history (API field and MK3.3 column); cross-user tests for upload IDs, local repositories and provider keys | FR3.20, SEC-1 (Module 1 endpoints) | API and LocalReposTab tests |
| 4 | Live checks once available: reset email on production; GitHub App authorize, cancel, revoke, rejection | FR2.8, FR3.7–3.11 | Manual, recorded in the test report |

Phases 2 and 3 change no architecture and add no dependencies. Correct the FR3.6 and FR3.20
rows in `docs/test-report.md`, which currently say "Implemented", when those phases land.

## O. Next tasks

1. Module 1 Phase 2: block account deletion while fix generation, validation or PR creation
   runs, and show the E3.8 message before the password step (FR3.6).
2. Module 1 Phase 3: "Used by" scans in local version history (FR3.20) and cross-user tests for
   Module 1 endpoints (SEC-1).
3. Cross-account tests for the remaining endpoints (SEC-1).
4. Seeded 2,000-finding benchmark for filter, sort and export (PER-2, PER-6).
5. UI-6 notifications and Esc on the remaining dialogs (UI-7).
