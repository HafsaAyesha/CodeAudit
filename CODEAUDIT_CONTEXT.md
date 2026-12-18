# CODEAUDIT_CONTEXT

The working context for CodeAudit development. Read it before each task and update it after.
Detailed requirements stay in their source documents; this file points to them.

**Architecture (read first).** "CodeAudit MUST follow strict four-layer architecture. No alternative architectural pattern or hybrid architecture may be introduced. Every new file, class, service, workflow and integration must belong to one of the approved layers. All dependencies must follow the approved downward layer hierarchy. Any architectural deviation requires explicit approval." The full rules, directory structure, module mapping
and enforcement are in [docs/architecture/LAYERED_ARCHITECTURE.md](docs/architecture/LAYERED_ARCHITECTURE.md).
Every coding agent must read that document before implementing any feature or modifying code.

## APPROVED ARCHITECTURE RULES

Derived from the SDS (Chapter 3: 3.1 to 3.3 architecture, 3.4 design models, 3.5 data design)
and the repository. The SDS isn't in the repository yet (there is no `sds` folder); it was read
from the approved copy supplied for this project.

**R1. Style.** Client–server with a modular backend and a task queue (SDS 3.3). React client
for presentation and input only; FastAPI API for short operations; Celery worker on Redis for
scans and fix validations; PostgreSQL for data. No microservices.

**R2. Where code runs.** In the API: authentication, profile, project settings, uploads,
findings, fix generation, delivery. In the worker: snapshot (M6), index (M5), analysers (M8, M9,
M11, M12) under the orchestrator (M7), aggregation (M13), validation. M10 runs offline and only
supplies the model.

**R3. Strict four-layer architecture (approved 8 Dec 2026, P.15).** Presentation → Business
Logic → Persistence → Database, in the backend (`app/presentation`, `app/business`,
`app/persistence`, PostgreSQL) and the frontend (`src/presentation`, `src/business`,
`src/persistence`, the backend API). Entry points outside the stack: `app/main.py` (startup and
wiring), `app/workers` (Celery tasks that call business workflows), `backend/pipeline` (M10
command-line scripts that call business). `app/core/config.py` holds settings.

| Code in | May import |
| --- | --- |
| backend presentation | business, core |
| backend business | persistence, core (the unit of work only through `business/transactions.py`) |
| backend persistence | core; from business only `entities`, `enums`, `exceptions` (data mapper) |
| workers | business, core, `persistence.redis` (Celery app, task names) |
| `main.py` | presentation, persistence, core |
| `pipeline/` | business, core |
| frontend presentation | presentation, business, styles |
| frontend business | business, persistence |
| frontend persistence | persistence, `business/entities` |

Rules for new code (details and placement in LAYERED_ARCHITECTURE.md sections 5 and 6):
- Routers parse the request, call one business function and shape the response. Bodies live in
  `presentation/api/schemas/`.
- Business services take a `UnitOfWork` first, work on entity dataclasses, raise
  `BusinessError(ErrorKind.X, code, message)` and commit. No FastAPI, SQLAlchemy, SQL, Redis,
  provider SDKs, subprocesses or direct file I/O.
- Repositories take the unit of work, return entities and never commit.
- External systems, files, ZIP, tools and PyTorch are reached only through `app/persistence`.
- Long work: business dispatches `persistence/redis/jobs.dispatch(NAME, ...)`; the task in
  `workers/tasks/` opens a unit of work and calls the business workflow, nothing more.
- No function-local imports of app code, no `importlib`/`__import__`, no dynamic `import()`.
- Frontend pages use `business/services/*`; only `persistence/api` imports axios; only
  `persistence/storage` uses browser storage.
- Enforced by `backend/tests/architecture/test_layers.py` and
  `frontend/tests/architecture/layers.test.ts`, run in CI as "Layered architecture rules".

**R4. Frontend placement.** `presentation/pages/<area>/` one component per screen or tab
(mockup IDs in comments), `presentation/components/` shared UI and display formatting,
`presentation/layouts/` shells, `presentation/navigation/` route guards, `business/` services,
hooks, state, rules and entities, `persistence/` API client, endpoints, storage and
configuration, `app/` routes, providers and bootstrap. Data comes only from the API.

**R5. Module boundaries.** Analysers share the `Analyser` interface
(`business/services/analysis/base.py`), are listed in `business/rules/registry.py` and don't
import each other, the frontend, GitHub or LLM code. GitHub calls live only in
`persistence/github/client.py`, LLM calls only in `persistence/llm/`, SMTP only in
`persistence/email/smtp.py`, tool processes only in `persistence/static_tools/`. Repository
acquisition (`business/services/analysis/snapshot.py`) is separate from analysis. Module 1 code
owns users, sessions, reset tokens, GitHub connections, local repositories and provider keys;
other modules read them through their repositories or Module 1 services, never write them.

**R6. API conventions.** JSON REST under `/api`, no version prefix (the frontend and API ship
together). Business raises `BusinessError(kind, ...)`; `presentation/exception_handlers` maps the
kind to the status and the body `{"detail": {"code", "message", "fields"?}}`. Every route
that takes an ID loads it through an ownership-checking service (`owned_project` and
equivalents) and answers 404 for another user's data. Long work returns 202 and is polled.

**R7. Data rules.** Every user-owned table links to `users` directly or through `projects` with
`ON DELETE CASCADE` (SDS 3.5). Enumerated columns get database CHECK constraints. Schema changes
go through Alembic only (`app/persistence/database/migrations`); `tests/integration/test_schema.py`
must show the migrations equal the models.
Passwords Argon2, keys Fernet, session and reset tokens stored as SHA-256 hashes.

**R8. Technology.** Only the stack in section C and the registry below. A new dependency needs a
requirement the existing stack can't meet, and is recorded in the registry.

**R9. Restrictions.** No webhooks or automatic scans; no execution of repository code; no
repository-provided config for tools; no duplicate APIs, tables or services for an existing
responsibility; no circular imports between modules; no generic frameworks, patterns or layers beyond R3.

**R10. Decisions and open questions.**
- Approved: hosting on Vercel, Neon and Upstash (owner's choice); uploads in 4 MB parts;
  migrations on API start.
- Assumption: theme also allows `SYSTEM` because mockup MK3.1 shows it (SDS 3.5.1 lists
  `LIGHT`, `DARK`).
- **Open (needs owner):** archives are stored in PostgreSQL (`stored_files`,
  `STORAGE_BACKEND=database`) because the Vercel API and the worker share no disk. The SDS
  describes "private, non-executable file storage". Functionally equivalent; switching to object
  storage would be a new service.
- **Approved 29 Nov 2026:** preview deployments share the production database, so
  `MIGRATE_ON_STARTUP` is set for the production target only. Migrations reach production only
  after a merge; a preview of a branch with a new migration runs on the current schema.

## PROJECT FILE AND DEPENDENCY REGISTRY

**Backend (`backend/app`).** The full structure and the module-by-module mapping are in
LAYERED_ARCHITECTURE.md sections 3 and 7. Where each responsibility lives:

| Item | Location | Responsibility | Layer / module |
| --- | --- | --- | --- |
| File | `main.py` | App factory, middleware, routers, request unit of work, migrations on start | Startup |
| File | `core/config.py` | Settings from environment | Core |
| Directory | `presentation/api/routers/` | `auth`, `me`, `llm_providers`, `github`, `local_repositories`, `uploads`, `projects`, `scans`, `findings`, `ai`, `health` | Presentation / all |
| Directory | `presentation/api/schemas/` | Request and response bodies (`auth`, `github`, `local_repositories`, `provider_keys`, `projects`, `scans`, `findings`, `ai`) | Presentation |
| Directory | `presentation/dependencies/` | `auth.py` (`get_auth`, `current_user`), `cookies.py`, `database.py` (`get_uow`) | Presentation / M1 |
| Directory | `presentation/exception_handlers/`, `presentation/middleware/` | `BusinessError` → HTTP; CORS | Presentation |
| Directory | `business/entities/`, `enums/`, `exceptions/` | Entity dataclasses, allowed values, `BusinessError`, `ErrorKind`, `DuplicateRecord` | Business |
| File | `business/transactions.py` | `UnitOfWork` type, `new_unit_of_work()` for worker tasks | Business |
| Directory | `business/rules/` | Rule catalogue (`catalogue.py`), analyser registry (`registry.py`) | Business / M8, M9, M11, M12 |
| Directory | `business/services/authentication/`, `profile/`, `repositories/` | Auth, sessions, profile, provider keys, accounts; GitHub connections, local repositories, uploads | Business / M1, M6 |
| Directory | `business/services/projects/`, `scans/`, `findings/`, `reports/` | Projects and configuration; scans; dashboard and findings; exports | Business / M2, M3, M7, M13 |
| Directory | `business/services/analysis/` | Index, exclusions, snapshot, analysers, aggregator, PR comments, ML manifest and predictor, ML preprocessing | Business / M5, M6, M8, M9, M11, M12, M13 |
| Directory | `business/services/fixes/` | Fix requests, validations, deliveries, context, prompt, edit application | Business / M4 |
| Directory | `business/services/evaluation/` | Dataset building, metrics, training and evaluation workflows | Business / M10 |
| Directory | `business/workflows/` | `scan.py`, `fix_generation.py`, `fix_validation.py` (run by the worker) | Business / M4, M7 |
| Directory | `persistence/database/` | `models/`, `migrations/`, `session.py`, `unit_of_work.py`, `migrate.py` | Persistence / Database |
| Directory | `persistence/repositories/`, `mappings/` | Queries and locks per area; ORM row ↔ entity | Persistence |
| Directory | `persistence/github/`, `llm/`, `email/`, `redis/` | GitHub, LLM providers, SMTP, Celery dispatch | Persistence |
| Directory | `persistence/filesystem/`, `storage/`, `static_tools/`, `ml/`, `security/` | Workspaces, ZIP, dataset files; archive storage; tool execution; model loading and training; hashing and encryption | Persistence |
| Directory | `workers/` | `celery_app.py`, `tasks/scans.py`, `tasks/fixes.py`, `tasks/system.py` | Worker entry point |
| Directory | `../pipeline/` | M10 command-line scripts, `labels.json` | Offline entry point |
| Directory | `../tests/unit`, `integration`, `architecture`, `e2e` | Test suites | Tests |

**Frontend (`frontend/src`).** `presentation/pages/auth/*` and `presentation/pages/settings/*`
(Module 1 screens MK1 to MK3.4), `presentation/pages/projects/*`, `presentation/pages/project/*`
(other modules), `presentation/components/*`, `presentation/layouts/*`,
`presentation/navigation/RequireAuth.tsx`; `business/entities/*`, `services/*`, `hooks/*`,
`state/*`, `rules/*`; `persistence/api/clients/http.ts`, `persistence/api/endpoints/*`,
`persistence/storage/preferences.ts`, `persistence/configuration/api.ts`; `app/bootstrap/main.tsx`,
`app/providers/*`, `app/routes/AppRoutes.tsx`; `styles/index.css`. The file-by-file history of
Module 1 phases 2 to 10 refers to the paths before P.15; the P.15 record maps old paths to new.

**Dependencies (all existing; none added in Phases 2 to 10, P.14 or P.15)**

| Package | Purpose | Layer / module |
| --- | --- | --- |
| fastapi, uvicorn, pydantic, pydantic-settings, email-validator, python-multipart | API, validation, settings, form uploads | Presentation, core |
| sqlalchemy, psycopg, alembic | ORM, driver, migrations | Persistence |
| celery[redis], redis | Job queue | Persistence (dispatch), worker |
| argon2-cffi, cryptography, pyjwt[crypto] | Password hashing, Fernet, GitHub App JWTs | Persistence / M1 |
| httpx | GitHub, Gemini and OpenAI HTTP calls | Persistence / M1, M4, M6 |
| anthropic | Anthropic provider client (`persistence/llm/anthropic.py`) | Persistence / M4 |
| networkx | Dependency graphs (pure computation) | Business / M5, M11 |
| bandit, detect-secrets, pylint, mypy, pycodestyle, radon, vulture | Analysis tools (SI-6) | Persistence (`static_tools/`) / M8, M12 |
| torch, transformers (optional `ml` extra) | GraphCodeBERT | Persistence (`ml/`) / M9, M10 |
| pytest, ruff (dev) | Tests, lint, format | Dev |
| Playwright (`@playwright/test`) (dev) | Chromium browser end-to-end tests | Frontend test tooling |
| react, react-dom, react-router, axios | Frontend (axios only in `persistence/api`) | Frontend |
| vite, typescript, vitest, testing-library, jsdom, oxlint (dev) | Build, tests, lint | Frontend |

SDS Table 3.1 also names PyGithub and Recharts; neither is used (GitHub calls go through httpx;
no screen needs charts). Recorded, not added.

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

- **Frontend:** React 19, Vite 8, TypeScript 7, React Router 8, Axios, Vitest and Testing Library,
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
- **Testing:** pytest against real PostgreSQL, Vitest, Playwright (Chromium e2e), ruff, oxlint, `tsc` in GitHub Actions.

## D. Architecture overview

Modular monolith in a strict four-layer architecture (R3, LAYERED_ARCHITECTURE.md). One backend
codebase serves the API and the worker.

- **Backend:** `app/presentation` (routers, schemas, dependencies, middleware, exception
  handlers) → `app/business` (entities, enums, exceptions, rules, services per area, workflows)
  → `app/persistence` (database models, migrations, session and unit of work, repositories,
  mappings, GitHub, LLM, SMTP, Redis, filesystem, storage, static tools, ML) → PostgreSQL.
- **Entry points:** `app/main.py`; `app/workers` (Celery tasks call `business/workflows`);
  `backend/pipeline` (M10 scripts call `business/services/evaluation`).
- **Frontend:** `src/presentation` (pages, components, layouts, navigation) → `src/business`
  (services, hooks, state, rules, entities) → `src/persistence` (axios client, endpoints,
  storage, configuration) → the API; `src/app` holds routes, providers and bootstrap.
- **Scan flow:** the scans service creates a Queued scan and dispatches `codeaudit.run_scan`
  through `persistence/redis/jobs.py`; the worker task calls `business/workflows/scan.py`, which takes a snapshot into a temporary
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
| M1 Authentication/Profile | Accepted (5 Dec 2026, owner's live run) | Register, login, lockout, reset, profile, password, theme, account deletion, GitHub, local repos, AI keys | None | test_auth, test_profile, test_github, test_local_repositories, test_ai_fixes, test_module1_integration, App.test |
| M2 Project Configuration | Verified | Projects, layers, mappings, dependency rules, rules, severities, thresholds, exclusions, PR comments | None known | test_projects, projects.test |
| M3 Analysis Dashboard | Verified | Dashboard, scans, history, findings, filters, details, ignore, exports | UI-6 toasts, UI-7 Esc on two dialogs, UI-9 text separation | test_findings, test_scans, frontend tests |
| M4 LLM Fix/Validation | Verified (fakes) | Generation, review, overlap checks, isolated validation, combined validation, PR and patch delivery | Not run against live providers or GitHub | test_ai_fixes, test_validation |
| M5 Parser/Indexer | Verified | Phase 8B (save, load, delete) done (17 Dec 2026): saved only after a completed full scan, under a new key per save, with a compare-and-set on `index_path` under the project row lock and the metadata written last; old blobs removed; a failed save keeps the previous index; `saved_index.load_index` returns None for every unusable case (incl. cross-project or cross-user keys); deletion through `index_store`. Phase 8A (index format and storage) done (17 Dec 2026): the existing `saved_index.py` (PR 45) extended rather than rebuilt: gzip JSON, `to_data`/`from_data` with edge validation through the shared `index.build_graph`, parse failures and edges with every line saved, format 5; new `persistence/storage/index_store.py` (new key per save, `read`, `delete_others`, project and user deletion; wired into scans in Phase 8B); atomic `LocalFileStore.put`. Phase 7 (hand-off) done (17 Dec 2026): `build_index(..., check=)` lets M7's 30-minute deadline stop indexing between files (M5 has no deadline logic of its own); `AnalysisContext.target_files` is a tuple; tests for the shared read-only index, stage order, targets vs context, and a timeout during indexing (no index saved, statuses and saved index unchanged). Phase 6 (parse failures) done (17 Dec 2026): `ParseFailure.category` (`syntax`, `newer_syntax`, `encoding`, `too_deep`; newer syntax reads as `syntax` on a 3.12 interpreter); PARSE_FAILED scan warnings now also carry `line` and `category`; tests for independent failures, a failed scan keeping finding statuses, and a PR scan where a valid file now fails (guard for incremental updates). Phase 5B (full dependency graph) done (17 Dec 2026): one edge per module pair holds every import (`imports`, smallest `lineno`, `type_only` only when all imports are type-only); type-only edges are kept, and M11 CA-ARCH-003 leaves them out through a `subgraph_view` of M5's graph (its findings and lines unchanged). Phase 5A (import kinds) done (17 Dec 2026): `ImportInfo.kind` is `runtime`, `conditional` or `type_only` (`type_only` kept and always equal to `kind == "type_only"`); aliased `TYPE_CHECKING` (`TC`, `t.TYPE_CHECKING`, `typing_extensions`) detected; the graph is unchanged until Phase 5B; saved-index format 4, and the decoder now restores alias pairs as tuples (Phase 4 left them as lists). Phase 4 (symbols and source locations) done (17 Dec 2026): `SymbolInfo(name, kind, lineno)` in `ModuleInfo.symbol_info` (kinds variable, constant, class, function, import; ALL_CAPS names are constants), `ImportInfo.aliases` now holds `(name, alias)` pairs for aliased names only, saved-index format 3; rules in `docs/analysers.md` "Symbols and locations" and the module-name table in `docs/module5-repository-index.md`. Phase 3 (safe parsing) done (17 Dec 2026): PEP 263 encoding detection, encoding problems reported as "cannot be decoded", parser MemoryError and collector RecursionError recorded as parse failures instead of crashing the scan. Phase 2 done (17 Dec 2026): discovery and exclusions verified, ownership documented (M7 `snapshot.py` is the only place for exclusions and limits; M5 indexes only the target files), 7 tests added, no code change. Phase 1 done (17 Dec 2026): read-only data model mapped to SDS Figure 3.13 (`docs/module5-repository-index.md`; frozen records, read-only mappings, frozen graph, `revision`, `exclusions_hash`, `get_modules`, `get_functions`, `get_import_graph`, `matches`, import aliases, module-level symbols incl. imported names). Discovery, exclusions, AST index, imports, parse errors; Python 3.12 grammar (Phase 3, OE-10); saved index per project (Phase 8: JSON entries and graph in Repository Storage, `projects.index_*`, deleted with the project and the account); incremental update for diff-aware scans (Phase 9, FR11.4, issue 31) | Nothing known for the SRS. Every file is still parsed each scan (owner's choice, 16 Dec 2026) | test_repository_index, test_index_grammar, test_saved_index (unit and integration), test_analysers, test_diff_scans |
| M6 Repository Integration | Verified (fakes) | ZIP validation, uploads in parts, GitHub snapshots, compare, diff-aware scans. Phase 1A (17 Dec 2026): SEC-1 tests on every M6 route, no leak found. Phase 1B (17 Dec 2026): SEC-2/3/4 on the GitHub path; download-token log leak fixed; production requires `https://` URLs. Phase 1C (17 Dec 2026): CON-3 and SEC-7 tests, M6 router boundary test; no problem found. M6 Phase 1 complete. Phase 2A (17 Dec 2026): the callback saves a confirmed connection before listing repositories (Sequence 3.14); a non-auth list failure keeps it Connected with an unknown count and a Refresh message, a 401 marks it Invalid; `GitHubError.temporary`; MK3.2 shows "Repository count unknown". Phase 2B (17 Dec 2026): named tests for FR3.7 to FR3.14, FR10.7, FR4.8 to FR4.10 and every State 3.25 transition, mapped in the `test_github.py` docstring; no app change. M6 Phase 2 complete. Phase 3A (18 Dec 2026): archive cases split into SRS and defensive groups (20,000 entries and the compressed upload cap added), every SRS rejection through the API, a rejected upload changes nothing, FR3.16 fields, FR3.20 lifecycle, FR3.19 fix after a new scan, FR3.21 every version deleted; mapped in the `test_local_repositories.py` docstring; no app change. `repository_count` kept (owner left it to Claude, 18 Dec 2026); updated SDS copy in project files `SDS/Update 2026-12-18 repository_count/`. Phase 3B (18 Dec 2026): FR3.18 Vitest tests (progress, success, rejection reason, for a repository and a version) and the PER-3 timing test (`benchmark` marker, runs in the normal suite; validation starts 0.06 s after the final part on local storage, 0.32 s on database storage). M6 Phase 3 complete. Phase 4A (18 Dec 2026): exclusions and the FR12.3 limits moved from `snapshot.py` (M6) to `services/scans/targets.py::select_targets` (M7), same messages and order; `Snapshot` holds workspace, root, revision and source type; the three callers clean the workspace when a limit fails (`docs/module6-repository-integration.md`). Phase 4B (18 Dec 2026): `remove_tree` logs a failed cleanup, retries once and logs an error if the retry fails, never changing the job result (our policy); a `worker_ready` sweep deletes `WORKSPACE_DIR` folders older than 45 minutes (our safeguard: FR12.7 30 minutes plus a margin); cleanup and snapshot tests. M6 Phase 4 complete. Phase 5A (18 Dec 2026): `classify()` per GitHub rate-limit docs; a secondary rate limit no longer marks a connection Invalid (bug fixed); reads retry once within the job deadline (`github.deadline`) or a 60-second per-call budget (our safeguard); zipball retried only before writing; every network error is a `GitHubError`. Phase 5B (18 Dec 2026): writes retry once after a confirmed rate limit; after a timeout, network error or 5xx GitHub is checked first and only a branch, PR, review or comment that is provably ours is used (`_our_branch`, `_our_pull`, `_our_review`, `_our_comment`; reviews carry `<!-- codeaudit-scan:{id} -->`); unreadable checks never retry; `GitHubError.branch_created`; the code exchange is never repeated after an unclear failure; REL-3 to REL-6 tests. M6 Phase 5 complete. Phase 6A (18 Dec 2026): open PR listing moved into M6 (`github_connections.open_pull_requests`; route and responses unchanged); revision mode refuses two names for one commit ("Base and head point to the same commit.", FR6.12) after both resolve; tests that the worker uses the SHAs saved at start and an architecture test that the scans service never lists PRs itself. Phase 6B (18 Dec 2026): the change set moved from `workflows/scan.py` into M6 `services/repositories/changes.py` with all four statuses and `previous_path` for renames, exclusions per the rename table, one compare request (no paging) and a clear failure at GitHub's 300-file limit; M7 analyses only added, modified and renamed Python files, as before. M6 Phase 6 complete. Phase 7A (18 Dec 2026): PR comments only for findings on lines the PR added or changed (FR17.8; findings on unchanged lines of a changed file used to be listed in the review body); named FR5.22, FR17.8 and FR17.9 tests; architecture test that only M13 selects and saves PR comments; 50/30 documented as our limits. Phase 7B (18 Dec 2026): named FR9.15 to FR9.19 delivery tests; a failed PR after our branch was made now names the leftover branch (only when the branch is provably ours; CodeAudit never deletes it); architecture test that only M4 saves deliveries. M6 Phase 7 complete. Phase 1A re-check (18 Dec 2026): SEC-1 route table re-verified against SRS 2.7 and SDS 3.5, all 40 cases pass, table added to `docs/module6-repository-integration.md`; no code change. Phase 1B re-check (18 Dec 2026): SEC-2/3/4 re-verified against SRS 2.7.4 and SDS 3.5.4; GitHub's echoed write-error text is now scrubbed of tokens (`_github_message`, our safeguard); credentials section added to the M6 doc. Phase 1C re-check (18 Dec 2026): CON-3 and SEC-7 re-verified; the GitHub snapshot path, previously not exercised, now has 7 isolation tests; no problem found; isolation section added to the M6 doc. Phase 2B re-check (18 Dec 2026): permissions pinned to SI-1.4, State 3.25 Invalid -> removed on account deletion tested, FR3.13 local search mapped; no bug. Phase 3A re-check (18 Dec 2026): SDS 3.5.6 stored sizes tested, FR3.16 visibility mapped, limits table in the M6 doc (20,000 entries is our safeguard: not in SRS 2.0 or SDS Chapter 3); no bug. Phase 3B re-check (18 Dec 2026): FR3.18 Vitest tests confirmed; PER-3 now also timed for single-request uploads (new repository and version); no bug. Phase 4A re-check (18 Dec 2026): three callers and revision handling confirmed; FR12.3 "at most" boundary test added; no bug. Phase 4B re-check (18 Dec 2026): fix generation workspace cleanup tested (completed and indexing error); found for M4: an indexing error in fix generation left cards GENERATING; fixed 18 Dec 2026 in M4 `workflows/fix_generation.py` (cards become Failed with a reason and Retry, E9.3; SDS 3.22) | GitHub App not registered; Phase 8 of the M6 plan | test_archives, test_github, test_diff_scans, test_m6_cross_account, test_m6_credentials, test_committed_credentials, test_m6_isolation, test_github_retry, test_m6_write_retries, test_m6_reliability, architecture/test_m6_boundaries |
| M7 Scan Orchestrator | Verified | Lifecycle, bounded concurrency, per-analyser status, time limit, stale-job expiry | Worker not deployed | test_scans |
| M8 Static Analysis | Verified | Security, correctness and reliability rules and tools; review corrections of 9 Dec 2026 (redaction boundary, reaching values, resource release, unreachable code, Bandit confirm-only) | CA-BUG-008 and CA-BUG-004 below 80% recall on the held-out split (tool limits); larger evaluation set needed | test_analysers, test_static_engine, test_static_pipeline |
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
| REL-6 GitHub/LLM outage isolated | Verified | GitHub: `test_m6_reliability.py` (M6 Phase 5B). LLM providers (18 Dec 2026, `test_llm_outage.py`): refused connections and timeouts through the real adapters fail only fix generation (one retry, reason, both attempts recorded, keys stay Verified) and key saving; scans, findings, exports, settings, validation, patch delivery, profile and uploads work and call no provider |
| USE-1 to USE-3 interaction counts | Implemented | Not measured in a usability test |
| USE-4 field errors keep values | Implemented | Form tests |
| USE-5 confirm destructive actions | Implemented | `ConfirmButton` |
| USE-6 same status labels | Implemented | Not audited screen by screen |
| USE-7 contrast, keyboard, not colour alone | Partly | Phase 10 keyboard check of Module 1 screens: forms submit with Enter, tab order follows the layout, focus visible, confirmations take focus and close on Esc, theme radio group uses arrow keys. Contrast not measured; other modules not audited |
| USE-8 usability test, 5 users | Not started | Needs real participants |
| PER-1 pages within 2 s | Measured locally (Module 1 pages) | Phase 10: 20 logged-in users, 300 loads of five Module 1 pages on a local production build: p95 1.42 s, max 1.59 s. Not measured on Vercel |
| PER-2 sort/filter 2,000 findings within 2 s | Not measured | Server-side filtering, no pagination |
| PER-3 archive validation within 5 s | Measured locally | Phase 10: validation and save of a small archive took 23 ms after the last part arrived. M6 Phase 3B (18 Dec 2026): a 48 MB archive in 4 MB parts, validation started 0.063 s (local storage) and 0.316 s (database storage) after the last part (`test_per3_validation_starts_within_5_seconds_of_the_final_part`, in CI). Not measured on Vercel |
| PER-4 Queued within 5 s | Implemented | Not measured |
| PER-5 300 files, 4 analysers, 10 min | Not Met: measured locally, 3 of 4 analysers | 13 Dec 2026: 300 generated files in 15.1 s on Python 3.12.3 in the development container; ML skipped (no model). The acceptance run on the OE-6 worker has not been made. docs/module8-static-analysis.md section 7 |
| PER-6 export 2,000 findings within 5 s | Not measured | |
| BO-3 80% recall, at most 10% FPR (STATIC) | Not Met (owner decision 13 Dec 2026: fix rules later, re-test on a new held-out split; Phase 12 corrections made; CA-BUG-008 expanded with an AST definite-assignment check; new held-out split still needed) | 13 Dec 2026 final run on fresh held-out split v2 (484 files, Python 3.12.3): overall recall 95.45% (231/242), FPR 0.11% (12/11,374); CA-BUG-008 50% and CA-REL-003 70% below the recall target. docs/module8-bo3-report.md |
| SEC-1 no cross-account access | Partly verified | Module 1 endpoints fully covered (Phases 9 and 10: profile, settings, GitHub, local repositories, upload IDs, provider keys, project handoff); projects covered; M6 routes covered (M6 Phase 1A, 17 Dec 2026, `test_m6_cross_account.py`: every GitHub, local repository, upload, pull request and folder route, guessed ids, no leak found); projects, settings, scans, findings, exports, fixes, validations, deliveries, provider keys and running jobs covered (18 Dec 2026, `test_cross_account.py`: owner's ids, guessed ids, and the second user's own project with the owner's child ids; no leak found). Every API route that takes a user resource is now swept |
| SEC-2 TLS everywhere | Implemented | Vercel HTTPS, `rediss://`, providers over HTTPS. M6 Phase 1B (17 Dec 2026): production settings refuse any `http://` `FRONTEND_URL`, `CORS_ORIGINS` entry, `GITHUB_API_URL` or `GITHUB_WEB_URL` (`config.py`); cookies are `Secure` in production (tested). 18 Dec 2026: `GEMINI_API_URL`, `OPENAI_API_URL` and `ANTHROPIC_API_URL` added to the check (CI-2). TLS versions (CI-1, CI-2) come from the hosts, not our code |
| SEC-3 secrets unreadable in DB | Implemented | argon2 hashes, Fernet for keys and tokens. M6 GitHub path verified (Phase 1B, `test_m6_credentials.py`): no App key, client secret, JWT, installation token, OAuth token or download token in any table, log line or traceback; `github_connections` columns pinned; no real token or key in committed files (`test_committed_credentials.py`). Backups copy the database, so they hold none either. Passwords and LLM keys verified (18 Dec 2026, `test_llm_credentials.py`): Argon2 hashes and Fernet tokens; no password, key or Fernet key in any table or log across register, password change and reset, three providers and every fix failure kind |
| SEC-4 keys never returned | Implemented | Provider endpoints return only status and the last four characters. M6 GitHub path verified (Phase 1B): no GitHub credential in any response, redirect or error across connect, repositories, branches, project, folders, pull requests, full and PR scans (with PR review) and revoke. LLM keys verified (18 Dec 2026, `test_llm_credentials.py`): a provider's echoed key no longer reaches fix cards or `llm_requests` (`without_key()`, our safeguard) |
| SEC-5 5 passwords per 15 min | Verified | test_auth lockout tests |
| SEC-6 code only sent on fix request | Implemented | Bounded context in `app/fixes/context.py` |
| SEC-7 repo code can't run | Implemented | Isolated tool subprocesses, empty configs, ZIP checks. M6 Phase 1C (17 Dec 2026, `test_m6_isolation.py`): a hostile repository (`setup.py`, `conftest.py`, `sitecustomize.py`, `usercustomize.py`, `.pth`, a package, and `pyproject.toml`/`setup.cfg`/`.pylintrc`/`mypy.ini` asking Pylint and mypy for a repository plugin and init hook) runs nothing through upload, snapshot, M5, real STATIC and M4 validation (CON-3); escaping archives (`..`, absolute, backslash, symlink, device entries) are rejected through the API as new repositories and versions and leave no file; the snapshot root is under WORKSPACE_DIR and M5 reads only under it. GitHub snapshot covered in the Phase 1C re-check. ARCHITECTURE, SE_STANDARDS, ML (real preprocessing, stub model) and M4 patch and PR delivery covered (18 Dec 2026, `test_analyser_isolation.py`): no marker, the repository's pycodestyle/Vulture/Radon configuration is not used, no file outside the configured folders |
| UI-6 toasts close after 5 s, errors dismissable | Not implemented | `Alert` is inline and static |
| UI-7 Enter submits, Esc closes dialogs | Partly | Esc missing on Request AI Fix dialog and Export popover |
| UI-9 text separate from code | Not implemented | Interface strings are inline in components |

## H. Current development state

- **Last completed task:** P.14 layered architecture refactor of Module 1 (branch
  `layered-architecture`, stacked on `m1-phase10-acceptance`). Module 1 (FE-1 to FE-5) was
  accepted by the owner on 5 Dec 2026 (P.13).
- **Current task:** none; next is Module 8 (Static Analysis Engine), built on the R3 layers.
- **Files being modified:** none.
- **Limitations:** production can't run scans until the worker is deployed; no ML model; GitHub
  App not registered.

## I. Completed work

- M0 to M12 of the build plan (PRs #1 to #16): every module, the Vercel deployment, uploads in
  parts, the reset-link and reset-email fixes, and the project documents.

## J. Remaining work

**Critical**
1. ~~SEC-1: cross-account tests for every endpoint that takes a project, scan, finding, upload,
   suggestion or validation ID.~~ Done 18 Dec 2026 (`test_m6_cross_account.py`,
   `test_cross_account.py`).
2. Deploy the worker (backlog, owner's call; needs Railway access).

**High**
3. Measure PER-2, PER-5 and PER-6 with generated data and fix what misses.
4. UI-6 notifications (success closes after 5 s, errors dismissable) and UI-7 Esc on the
   remaining dialogs.
5. ~~REL-6: tests for GitHub or LLM outage leaving other features usable.~~ Done 18 Dec 2026
   (`test_m6_reliability.py`, `test_llm_outage.py`).

**Medium**
6. UI-9: move interface text into message files.
7. USE-7: contrast and keyboard audit of all screens.
8. FR19.8 and FR19.9 evaluation scripts; BO-3 to BO-5 measurement on labelled cases.
9. Train and export the ML model (BO-1), then enable FR14 in production.

**Low**
10. Rate-limit `POST /api/auth/forgot-password` per email and IP (not an SRS requirement;
    prevents email spam).
11. Abandoned upload parts (never assembled) stay until the user's next upload or account
    deletion. Parts of a rejected upload are now removed at once (Phase 7).
12. Check Neon and Upstash versions against OE-4.

## K. Known bugs and technical debt

| Bug | Severity | Location | Impact | Proposed fix | Status |
| --- | --- | --- | --- | --- | --- |
| Leftover production test account "deploy-check" with a queued scan | Low | Production database | Clutter; can't delete while queued | Delete once the worker runs | Open |
| GitHub operations reached public repositories not granted to the installation | High | `services/github.py` and callers | SEC-1 / FR3.12: access beyond what the user granted | Check the installation's repository list on every operation | Fixed, M1 Phase 5 |
| Account deletion not blocked by fix, validation or PR jobs | High | `services/accounts.py` | Deletes data under a running job | Check all four job types (FR3.6) | Fixed, M1 Phase 4 |
| "Your session has expired." notice never shown | Medium | `auth/AuthProvider.tsx` | E2.7 notice lost; the guard's redirect replaced it | Redirect through `RequireAuth` with the notice | Fixed, M1 Phase 4 |
| Local version history lacks "Used by" scans | Medium | `api/routes/local_repositories.py`, `LocalReposTab.tsx` | FR3.20 and MK3.3 not met | Add scan numbers per version | Fixed, M1 Phase 6 |
| Forgot-password timing differs for registered emails | Medium | `api/routes/auth.py` | Response time can hint that an account exists | Send through the worker once deployed | Open |
| A scan or fix started in the moment between the deletion check and its commit isn't blocked | Low | `services/accounts.py` | That job fails when its rows vanish; no data of another user is touched | Take the account lock when starting scans and fixes too | Open |
| Abandoned upload parts kept | Low | `api/routes/uploads.py` | Storage use | Expire parts older than a day | Partly fixed, M1 Phases 7 and 9 (rejected parts removed; pending parts capped at 50 MB per user; abandoned parts still kept) |
| No rate limit on forgot-password | Low | `api/routes/auth.py` | Can send many reset emails | Limit per email and IP | Open |
| GitHub's zipball download token written to logs | Medium | `persistence/github/client.py` (httpx INFO request log) | SEC-3: GitHub redirects a zipball to codeload with `?token=...`; httpx logged that URL | Redact `token`, `access_token` and `client_secret` query values in the `httpx` logger | Fixed, M6 Phase 1B |
| A GitHub network error (connection reset, DNS) is not caught | Low | `persistence/github/client.py` | The API answers a plain 500 instead of a GitHub error message; no credential leaks (tested) | Classify transport errors as `GitHubError` (M6 Phase 5A, FR10.6) | Fixed, M6 Phase 5A: every GitHub call turns network errors into a `GitHubError` (503, temporary); reads are retried once |

## L. Architecture and implementation decisions

| Decision | Reason | Alternatives | Impact |
| --- | --- | --- | --- |
| Vercel services for frontend and API, worker elsewhere | Owner's hosting choice; Vercel functions can't run Celery | All on Railway (SRS OE-3) | Worker deployed separately |
| Uploads over 4 MB sent in 4 MB parts | Vercel 4.5 MB request limit; keeps the 50 MB limit (FR3.17) | Direct-to-storage uploads | Extra uploads endpoints |
| Migrations on API start under an advisory lock | Vercel has no release step | Manual migrations | `MIGRATE_ON_STARTUP` |
| Archives stored in Postgres (`STORAGE_BACKEND=database`) | API and worker share no disk | Object storage | Simple; fine at 50 MB limits |
| Reset email sent in the request | Vercel may freeze the instance after the response | Background task | Slightly slower request |
| ML preprocessing with `ast` instead of tree-sitter | Same data-flow edges without a native dependency | tree-sitter | Documented deviation from SI-5; owner confirmed keeping it on 9 Dec 2026 |
| Layered architecture with an import test (P.14) | Owner's request, 8 Dec 2026: routes held queries and engines imported services | Keep the modular layout | Superseded by P.15 |
| Strict four-layer architecture for the whole codebase (P.15) | Owner's master prompt, 8 Dec 2026 | Module-by-module migration (P.14) | All 13 modules, backend and frontend; business works on entity dataclasses through a unit of work; architecture tests in CI |
| Business entities as dataclasses, ORM rows mapped in persistence | Business may not import ORM models | Pass ORM rows; Pydantic models | Repositories copy entity fields to rows on `save()` |
| PR creation marked by a Postgres advisory transaction lock per user | PR creation runs inside the request and stores no status; the lock ends with the transaction, even on a crash | A status column on deliveries | No schema change; deletion checks it without waiting |
| M5 parses with `ast.parse(..., feature_version=(3, 12))` (16 Dec 2026) | OE-10 and SRS Table 2.22: syntax newer than Python 3.12 is a parse failure, also when the worker runs a newer interpreter | Rely on the worker image's Python 3.12 only | Development on 3.13+ behaves like production; the parse-failure message is "syntax error at line N (syntax newer than Python 3.12)" on 3.13+ and "syntax error at line N" on 3.12 (wording changed in M5 Phase 3, 17 Dec 2026) |
| M5 saved index: JSON entries and graph; diff-aware scans reuse unchanged entries but still parse every file (owner's choice on 16 Dec 2026) | FR11.4 and SDS 3.5; redaction, M12 duplication and fix context read every file's tree and source, so trees stay parsed; JSON never runs code (CON-3) | Lazy trees (changes outside M5); pickled trees (code-execution risk) | Only full scans save the index (it describes the project's branch or upload version); a diff-aware scan reuses it when its base revision and exclusions hash match, and a content-hash check catches changes a three-dot compare misses. Stored under `index/<user>/<project>/index.json` with the existing file store; a failed save is logged and never fails the scan |
| M5 index is read-only (Phase 1, 17 Dec 2026) | SDS Figure 3.13; one shared index for all analysers (FR11.5) must not be changed by any of them | Copy the index per analyser | Frozen dataclasses with tuples, `MappingProxyType`, `networkx.freeze`; trees can't be frozen, so a test checks analysers leave them unchanged. `RepositoryParser` stays as module-level functions; `updateIndex` is `build_index(saved=, changed=)` returning a new index. Saved-index format raised to 2 |
| M5 symbols carry a kind and line; import aliases stored as `(name, alias)` pairs (Phase 4, 17 Dec 2026) | FR11.2 (symbols and locations); owner's Phase 4 brief | Keep the Phase 1 per-name alias tuple padded with `None` | `ModuleInfo.symbols` stays as plain names built from `symbol_info`; the only reader of `aliases` was the saved-index decoder. Saved-index format raised to 3: an older saved index is ignored (the whole repository is indexed) until the next full scan saves a new one |
| M5 graph keeps every import, type-only ones included; analysers filter (Phase 5B, 17 Dec 2026) | FR11.2 and SDS Figure 3.13 `getImportGraph()`: the index records the repository; policy belongs to each analyser | Keep dropping type-only imports in M5 | Edge data `imports`, `lineno` (smallest), `type_only` (all type-only). M11 CA-ARCH-003 uses a view without type-only edges and reports the first runtime import line, so findings are unchanged. CA-ARCH-001/002 already filtered `import_edges()` |
| Saved index: new key per save plus compare-and-set on `projects.index_path` (Phase 8B, 17 Dec 2026) | Owner's Phase 8 brief; REL-3; one fixed key could leave a half-written index under the live path | Overwrite one fixed key (PR 45) | The index is saved after the scan's final commit, so a failed save never changes the scan. Only full scans save, as before. Diff-aware scans keep using it through `saved_index.load` (FR11.4) |
| No Python file left after exclusions fails the scan (M5 Phase 2, documented 17 Dec 2026) | The SRS does not define this case | Complete with no findings | "No Python files to analyse after exclusions."; earlier findings stay unchanged (FR12.7). See `docs/module5-repository-index.md` |

## M. Testing and verification

- **Commands:** `cd backend && uv run ruff check . && uv run ruff format --check . && uv run pytest` (needs a role that can create databases, for `tests/integration/test_schema.py`);
  `cd frontend && npm run lint && npm run build && npm test`.
- **Last results:** M6 Phase 4B re-check (18 Dec 2026, `claude/project-thread-2vz8kq`): full backend run on Python 3.12.13 (local PostgreSQL 16): 1,828 tests, 1,826 passed, 2 skipped (2 new in `tests/integration/test_m6_workspaces.py`; no existing test changed; no app code changed); ruff, format and 54 architecture tests clean. Removing fix generation's `finally` cleanup fails both new cases. M6 Phase 4A re-check (18 Dec 2026, `claude/project-thread-2vz8kq`): full backend run on Python 3.12.13 (local PostgreSQL 16): 1,826 tests, 1,824 passed, 2 skipped (1 new in `tests/unit/test_targets.py`; no existing test changed; no app code changed); ruff, format and 54 architecture tests clean. Changing `>` to `>=` in `select_targets()` fails the new test. M6 Phase 3B re-check (18 Dec 2026, `claude/project-thread-2vz8kq`): full backend run on Python 3.12.13 (local PostgreSQL 16): 1,825 tests, 1,823 passed, 2 skipped (4 new PER-3 cases in `tests/integration/test_local_repositories.py`; no existing test changed; no app code changed); ruff, format and 54 architecture tests clean; `LocalReposTab.test.tsx` 10 passed (frontend unchanged). M6 Phase 3A re-check (18 Dec 2026, `claude/project-thread-2vz8kq`): full backend run on Python 3.12.13 (local PostgreSQL 16): 1,821 tests, 1,819 passed, 2 skipped (1 new in `tests/integration/test_local_repositories.py`; no existing test changed; no app code changed); ruff, format and 54 architecture tests clean. Swapping the two sizes in the service failed only the new test. M6 Phase 2B re-check (18 Dec 2026, `claude/project-thread-2vz8kq`): full backend run on Python 3.12.13 (local PostgreSQL 16): 1,820 tests, 1,818 passed, 2 skipped (2 new in `tests/integration/test_github.py`; no existing test changed; no app code changed); ruff, format and 54 architecture tests clean; the 4 mapped Vitest files: 38 passed (frontend unchanged). M6 Phase 1C re-check (18 Dec 2026, `claude/project-thread-2vz8kq`): full backend run on Python 3.12.13 (local PostgreSQL 16): 1,818 tests, 1,816 passed, 2 skipped (7 new in `tests/integration/test_m6_isolation.py` for the GitHub snapshot; no existing test changed; no app code changed); ruff, format and 54 architecture tests clean. Removing the snapshot's workspace cleanup and top-folder handling made all 7 fail. M6 Phase 1B re-check (18 Dec 2026, `claude/project-thread-2vz8kq`): full backend run on Python 3.12.13 (local PostgreSQL 16): 1,811 tests, 1,807 passed, 2 failed, 2 skipped. The 2 failures came from the first version of the new redaction, which also replaced the 1-character test token inside ordinary words. A minimum token length of 8 fixed it, and the 3 affected files were re-run: 100 passed. 7 new tests in `test_m6_credentials.py` (6 write-error statuses and 1 ordinary-text case; 3 failed on the old client); ruff, format and 54 architecture tests clean. M6 Phase 1A re-check (18 Dec 2026, `claude/project-thread-2vz8kq`, docs only): test_github 48, test_local_repositories 28, test_archives 27, test_diff_scans 47, test_m6_cross_account 40, architecture 54, all passed. M6 Phase 7B fix delivery (18 Dec 2026, `claude/project-thread-2vz8kq`): full backend run on Python 3.12.13 (local PostgreSQL 16): 1,804 tests, 1,802 passed, 2 skipped (19 new: 16 in `tests/integration/test_validation.py`, 2 in `tests/integration/test_m6_write_retries.py`, 1 in `tests/architecture/test_m6_boundaries.py`; `test_delivery_failure_leaves_fixes_approved` now expects the leftover-branch sentence, because its branch was created before the PR failed); ruff, format and 54 architecture tests clean; frontend unchanged. Without the deliveries change the leftover-branch test fails. M6 Phase 7A PR comments (18 Dec 2026, `claude/project-thread-2vz8kq`): full backend run on Python 3.12.13 (local PostgreSQL 16): 1,785 tests, 1,783 passed, 2 skipped (14 more: 14 new tests in `tests/integration/test_diff_scans.py` replacing `test_findings_outside_the_diff_share_the_review_id`, which asserted the old file-level rule, plus 1 in `tests/architecture/test_m6_boundaries.py`); ruff, format and 53 architecture tests clean; frontend unchanged. The old eligibility rule fails 2 of the new tests. M6 Phase 6B change set (18 Dec 2026, `claude/project-thread-2vz8kq`): full backend run on Python 3.12.13 (local PostgreSQL 16): 1,771 tests, 1,769 passed, 2 skipped (22 new: 17 in new `tests/unit/test_changes.py`, 4 in `tests/integration/test_diff_scans.py`, 1 in `tests/architecture/test_m6_boundaries.py`; every existing diff-scan and PR-comment test passes unchanged; the `test_diff_scans.py` fake can now send any compare answer); ruff, format and 52 architecture tests clean; frontend unchanged. The boundary test fails on the old `scan.py`. M6 Phase 6A PR listing and revisions (18 Dec 2026, `claude/project-thread-2vz8kq`): full backend run on Python 3.12.13 (local PostgreSQL 16): 1,749 tests, 1,747 passed, 2 skipped (11 new: 9 in `tests/integration/test_diff_scans.py`, 2 in `tests/architecture/test_m6_boundaries.py`; the `test_diff_scans.py` fake now filters PRs by state and base and lets a test move a branch; no assertion weakened); ruff, format and 51 architecture tests clean; frontend architecture 4 passed (frontend unchanged). The boundary test fails on the old scans service. M6 Phase 5B write retries and REL-3 to REL-6 (18 Dec 2026, `claude/project-thread-2vz8kq`): full backend run on Python 3.12.13 (local PostgreSQL 16): 1,738 tests, 1,736 passed, 2 skipped (46 new: 31 in `tests/unit/test_github_retry.py`, 7 in new `tests/integration/test_m6_write_retries.py`, 8 in new `tests/integration/test_m6_reliability.py`; the network-error test now expects the new code-exchange and unconfirmed-write messages and counts POSTs only; the `test_diff_scans.py` fake answers review and comment list GETs); ruff, format and 49 architecture tests clean; frontend 112 passed (1 new in `scans.test.tsx`), oxlint and build clean. On the old client 4 of the 7 write integration tests fail; the REL tests pass on old and new code (they confirm existing behaviour). M6 Phase 5A GitHub retries (18 Dec 2026, `claude/project-thread-2vz8kq`): full backend run on Python 3.12.13 (local PostgreSQL 16): 1,692 tests, 1,690 passed, 2 skipped (46 new: 44 in new `tests/unit/test_github_retry.py`, 1 in `test_github.py`, 1 in `test_diff_scans.py`; `test_m6_credentials.py::test_transport_failure_traceback_holds_no_credential` now expects a `GitHubError` instead of a raw `httpx.ConnectError`, with stricter traceback checks; a test-wide fixture replaces the retry wait); ruff, format and architecture tests clean. Both integration tests fail on the old client (the secondary limit gave 409 "GitHub authorization required" because the connection was marked Invalid). M6 Phase 4B cleanup and sweep (18 Dec 2026, `claude/project-thread-2vz8kq`): full backend run on Python 3.12.13 (local PostgreSQL 16): 1,646 tests, 1,644 passed, 2 skipped (28 new: 11 in new `tests/unit/test_workspace.py`, 17 in new `tests/integration/test_m6_workspaces.py`; no existing test changed); ruff, format and architecture tests clean. Restoring the old silent `rmtree(ignore_errors=True)` made 5 of the new tests fail. M6 Phase 4A snapshot split (18 Dec 2026, `claude/project-thread-2vz8kq`): full backend run on Python 3.12.13 (local PostgreSQL 16): 1,618 tests, 1,616 passed, 2 skipped (15 new: 6 in new `tests/unit/test_targets.py`, 1 in `tests/architecture/test_m6_boundaries.py`, 8 in new `tests/integration/test_m6_snapshot_split.py`; signature updates in `test_github.py`, `test_m6_isolation.py` and `test_archives.py`, no assertion weakened); ruff, format and architecture tests clean. The boundary test fails on the old `snapshot.py`; removing the fix-generation cleanup makes its limit test fail. M6 Phase 3B progress and PER-3 (18 Dec 2026, `claude/project-thread-2vz8kq`): full backend run on Python 3.12.13 (local PostgreSQL 16): 1,603 tests, 1,601 passed, 2 skipped (2 new: the PER-3 benchmark on local and database storage); `pytest -m benchmark -s`: 48 MB archive, validation started 0.063 s and finished 0.017 s after it (total 0.117 s) on local storage, started 0.316 s, finished 0.015 s (total 1.203 s) on database storage; ruff, format and architecture tests clean; frontend 111 passed (4 new in `LocalReposTab.test.tsx`; removing the progress bar, the success message or the version error made 3 of them fail), oxlint and build clean. M6 Phase 3A upload tests (18 Dec 2026, `claude/project-thread-2vz8kq`): full backend run on Python 3.12.13 (local PostgreSQL 16): 1,601 tests, 1,599 passed, 2 skipped (20 new cases: 2 in `tests/unit/test_archives.py`, 18 in new `tests/integration/test_m6_uploads.py`; archive tests regrouped, none renamed or changed; no app code changed); ruff, format and architecture tests clean. Moving the fix-work cancellation before the archive check, or keeping the previous archive, made 4 of the new cases fail. M6 Phase 2B named tests (17 Dec 2026, `claude/project-thread-2vz8kq`): full backend run on Python 3.12.13 (local PostgreSQL 16): 1,581 tests, 1,579 passed, 2 skipped (18 new cases: 14 in `tests/integration/test_github.py`, 1 in `tests/integration/test_diff_scans.py`, 3 in `tests/integration/test_projects.py`; no existing test changed; no app code changed); ruff and format clean; frontend 107 passed (1 new in `projects.test.tsx`), oxlint and build clean. M6 Phase 2A link fix (17 Dec 2026, `claude/project-thread-2vz8kq`): full backend run on Python 3.12.13 (local PostgreSQL 16): 1,563 tests, 1,561 passed, 2 skipped (19 new: 9 in `tests/integration/test_github.py`, 10 in new `tests/unit/test_github_errors.py`; every existing GitHub test passes unchanged; 15 of the new cases fail on the old code); ruff, format and 48 architecture tests clean; frontend 106 passed (3 new in `GitHubTab.test.tsx`), oxlint and build clean. M6 Phase 1C isolation (17 Dec 2026, `claude/project-thread-2vz8kq`): full backend run on Python 3.12.13 (local PostgreSQL 16): 1,544 tests, 1,542 passed, 2 skipped (16 new: 14 in new `tests/integration/test_m6_isolation.py`, 2 in new `tests/architecture/test_m6_boundaries.py`; no existing test changed; no app code changed); ruff, format and 48 architecture tests clean. Checks that the tests can fail: the hostile `.pylintrc` and plugin did run when Pylint and mypy were run by hand in the repository folder, and removing the path and link checks from `archives.py` made all 10 escaping-archive cases fail. M6 Phase 1B credentials and HTTPS (17 Dec 2026, `claude/project-thread-2vz8kq`): full backend run on Python 3.12.13 (local PostgreSQL 16): 1,528 tests, 1,526 passed, 2 skipped (19 new: 9 in new `tests/integration/test_m6_credentials.py`, 8 in `tests/unit/test_config.py`, 2 in new `tests/unit/test_committed_credentials.py`; no existing test changed); ruff, format and architecture tests clean. The flow test failed before the fix (download token in the httpx log) and passes after; removing the log filter makes it fail again. M6 Phase 1A cross-account tests (17 Dec 2026, `claude/project-thread-2vz8kq`): M6 baseline before the change: test_github 24, test_local_repositories 26, test_archives 25, test_diff_scans 19 (the plan expected 24, 20, 19, 13), architecture 46, all passed. Full backend run on Python 3.12.13 (local PostgreSQL 16): 1,509 tests, 1,507 passed, 2 skipped (40 new cases in `tests/integration/test_m6_cross_account.py`, local and database storage; no existing test changed; no app code changed); ruff, format and architecture tests clean. A mutation check (ownership removed from `owned_project`) made 14 of the new cases fail. M5 Phase 8B save, load and delete (17 Dec 2026, `claude/m5-phase8b-index-saving`): full backend run on Python 3.12.13, 1,469 tests: 1,467 passed, 2 skipped (30 new cases in `tests/integration/test_saved_index.py`, each on local and database storage; `test_full_scan_saves_the_index` renamed `test_successful_scan_saves_index` and updated for the new key layout; Phase 7's indexing-timeout test also checks that no new blob exists); `STORAGE_BACKEND=database` run of `test_scans.py`, `test_saved_index.py` and `test_projects.py`: 121 passed; ruff, format and architecture tests clean. M5 Phase 8A index format and storage (17 Dec 2026, `claude/m5-phase8a-index-format`): full backend run on Python 3.12.13, 1,439 tests: 1,437 passed, 2 skipped (16 new: 9 in `tests/unit/test_repository_index.py`, 1 in new `tests/unit/test_file_store.py`, 6 `index_store` cases in `tests/integration/test_saved_index.py` on local and database storage; 2 saved-index tests and 1 integration assertion updated for the gzip format); `STORAGE_BACKEND=database` run of `test_scans.py` and `test_saved_index.py`: 64 passed; ruff, format and architecture tests clean. M5 Phase 7 hand-off (17 Dec 2026, `claude/m5-phase7-handoff`): full backend run on Python 3.12.13, 1,423 tests: 1,421 passed, 2 skipped (5 new: 3 in `tests/integration/test_scans.py`, 1 in `tests/integration/test_diff_scans.py`, 1 in `tests/unit/test_repository_index.py`; three test call sites now pass `target_files` as a tuple); ruff, format and architecture tests clean. M5 Phase 6 parse failures (17 Dec 2026, `claude/m5-phase6-parse-failures`): full backend run on Python 3.12.13, 1,418 tests: 1,416 passed, 2 skipped (9 new: 6 in `tests/unit/test_repository_index.py`, 2 in `tests/integration/test_static_integration.py`, 1 in `tests/integration/test_diff_scans.py`; no existing test changed); the category tests also pass on Python 3.13 (`newer_syntax` there); ruff, format and architecture tests clean; frontend 103 passed. M5 Phase 5B full dependency graph (17 Dec 2026, `claude/m5-phase5b-import-graph`): full backend run on Python 3.12.13, 1,409 tests: 1,407 passed, 2 skipped (4 new: 2 in `tests/unit/test_repository_index.py`, 2 in `tests/unit/test_analysers.py`; `test_parse_failures_and_graph` updated for the new edge data; `test_type_checking_imports_are_not_cycles` and every other CA-ARCH test unchanged and passing); ruff, format and architecture tests clean. M5 Phase 5A import kinds (17 Dec 2026, `claude/m5-phase5a-import-kinds`): full backend run on Python 3.12.13, 1,405 tests: 1,403 passed, 2 skipped (24 new cases: 23 in `tests/unit/test_repository_index.py`, 1 in `tests/unit/test_saved_index.py`; no existing test changed; all CA-ARCH tests pass unchanged); ruff, format and architecture tests clean. M5 Phase 4 symbols and source locations (17 Dec 2026, `claude/m5-phase4-symbols`): full backend run on Python 3.12.13, 1,381 tests: 1,379 passed, 2 skipped (14 new cases from 8 tests in `tests/unit/test_repository_index.py`; one Phase 1 test updated for the new alias format); ruff, format and architecture tests clean. M5 Phase 3 safe parsing (17 Dec 2026, `claude/m5-phase3-safe-parsing`): full backend run on Python 3.12.13 gave 1,361 passed, 3 failed, 2 skipped; the 3 failures were in `test_static_unanalysed_files.py`, whose real-tool cases relied on Module 5 ignoring an unknown coding cookie. That file now lets Module 5 index with a valid cookie and restores the unknown one before the tools run, plus one test for the new agreement; re-run of that file: 22 passed. Totals: 1,367 tests, 1,365 passed, 2 skipped. `test_repository_index.py` and `test_index_grammar.py` also pass on Python 3.13 (45 passed). Ruff, format and architecture tests clean. M5 Phase 2 (17 Dec 2026, `claude/m5-phase2-exclusions`): full backend run on Python 3.12.13, 1,344 tests: 1,342 passed, 2 skipped (7 new); ruff, format and architecture tests clean. M5 Phase 1 (17 Dec 2026, `claude/m5-phase1-index-model`): full backend run on Python 3.12.13, 1,337 tests: 1,335 passed, 2 skipped (main before, from the PR 45 run: 1,323 tests, 1,321 passed counting the test fixed in that PR, 2 skipped); 14 new in `tests/unit/test_repository_index.py`; ruff, format and architecture tests clean. BO-3 held-out v2 re-run (not `--final`) before and after the change: identical results (recall 239/242, FP 9). M5 Phases 8 and 9 (16 Dec 2026, same branch): full backend run on Python 3.12.13, 1,323 tests: 1,320 passed, 2 skipped, 1 failed (`test_a_scan_builds_one_index_and_static_parses_nothing`: its stand-in for `build_index` did not accept the new keyword arguments; it now forwards them, and the file's 18 tests pass); ruff, format and architecture tests clean. New: `tests/unit/test_saved_index.py` (7), `tests/integration/test_saved_index.py` (15, local and database storage). M5 Phase 3 (16 Dec 2026, `claude/project-thread-1vl0k6`): Python 3.12 grammar for parsing; new `tests/unit/test_index_grammar.py` (7 tests; the newer-interpreter test is skipped on 3.12 and passes on Python 3.13). Full backend run on Python 3.12.13: 1,301 tests, 1,299 passed, 2 skipped (M9 model files; the 3.13-only test); ruff and format clean. Baseline before the change on Python 3.12.13: backend 1,293 passed, 1 skipped; frontend 103 passed. Earlier: Module 8 acceptance tests (9 Dec 2026, `module8-static-review`): backend 490 passed on Python 3.13; 489 passed and 1 skipped (torch not installed) on Python 3.12.3; ruff and format clean. Fixed: detect-secrets now runs with `--no-verify` (it was contacting Slack and Stripe to check found secrets), and crash logs keep the stack but not the exception message. Earlier: Module 8 review run on `module8-static-review` (9 Dec 2026): backend 455 passed (after merging main); ruff and format clean; BO-3 held-out recall 96.5%, FPR 0.09%; PER-5 benchmark 15.3 s for 300 files (3 of 4 analysers). P.15 review fixes (9 Dec 2026) on `strict-four-layers`: backend 387 passed, ruff and format clean; frontend 103 passed, oxlint, tsc and build clean. P.15 local run on `strict-four-layers`: backend 382 passed (unit, integration, architecture, e2e); ruff and format clean; `alembic check` clean; frontend 103 passed (99 + 4 architecture), oxlint, tsc and build clean. P.14 local run on `layered-architecture`: backend 353 passed (349 + 4 architecture tests); ruff and format clean; frontend not changed (API paths unchanged), last result 99 passed. Phase 10 local run on `m1-phase10-acceptance`: backend 349 passed, frontend 99 passed; ruff, format, oxlint, tsc and build clean. Phase 9 run: backend 342, frontend 92. Run on branch `m1-phase8-llm-keys`: backend 334 passed, frontend 92
  passed. Phase 7 run: backend 321 passed, frontend 90 passed. Phase 6 run: backend 305 passed, frontend 90 passed. Phase 5 run: backend 301 passed, frontend 83 passed. Phase 4 run on `m1-phase4-profile`: backend 288 passed, frontend 74
  passed. Phase 3 local run: backend 269 passed, frontend 70 passed. CI on commit `0c5485d` (merged as `59853d2`): backend, frontend and Vercel
  preview checks passed. Earlier full local run: backend 244 passed, frontend 64 passed.
- **Not run:** live GitHub and LLM tests, the real ML forward-pass test in CI (PyTorch not
  installed), performance measurements beyond PER-1 and PER-3 for Module 1, usability test.
- **Environment:** tests need Postgres (`codeaudit_test`) and Redis running locally.

## N. Blockers and external dependencies

| Blocker | Needed from | Status |
| --- | --- | --- |
| Railway worker | Owner: Railway token, network access to `backboard.railway.com` | Backlog |
| Password-reset email check | Owner: try a reset on the live site | Done 5 Dec 2026 (Module 1 accepted) |
| GitHub App registration | Owner | Done 29 Nov 2026: App `codeaudit-github-app` registered, all five `GITHUB_APP_*` set in Vercel production and redeployed. Live run by the owner done 5 Dec 2026 |
| Trained ML model | Labelled dataset and a training run | Not started |
| Vercel previews fail ("Resource provisioning failed") | Owner: free Neon branches (delete old preview branches) or turn off per-preview branching | Open since 29 Nov 2026; production deploys work |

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
| Authorization | `api/deps.py` (`current_user`, `owned_project` in `services/projects.py`), per-user queries in services | `RequireAuth`, session-expiry handling in `AuthProvider` |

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
| 2 | Done: database constraints and migration tests (P.5) | SDS 3.5.1–3.5.7, SEC-1 data ownership | `tests/test_schema.py` |
| 3 | Done: authentication (P.6) | FR1.x, FR2.x, FR3.5 | `test_auth.py`, `App.test.tsx` |
| 4 | Done: profile and account management (P.7) | FR3.1–FR3.4, FR3.6, FR3.7, E3.1–E3.10 | `test_profile.py`, `App.test.tsx` |
| 4b | Done in Phase 6: "Used by" scans. Still open: cross-user tests for upload IDs and provider keys. Was: Add "Used by" scans to local version history (API field and MK3.3 column); cross-user tests for upload IDs, local repositories and provider keys | FR3.20, SEC-1 (Module 1 endpoints) | API and LocalReposTab tests |
| 5 | Done in code: GitHub App authorization (P.8) | FR3.7–FR3.12, E3.11–E3.18, SI-1.1, SI-1.4 | `test_github.py`, `GitHubTab.test.tsx` |
| 5b | Live checks once available: reset email on production; GitHub App authorize, cancel, revoke, rejection | FR2.8, FR3.7–3.11 | Manual, recorded in the test report |

Phases 3 and 4 changed no architecture and added no dependencies. The FR3.6 row in
`docs/test-report.md` was corrected in Phase 4; correct the FR3.20 row when 4b lands.

### P.5 Phase 2 record: database and backend foundation (29 Nov 2026)

- **Status:** complete in code and tests. `MIGRATE_ON_STARTUP` limited to production in Vercel (R10) before pushing.
- **Reviewed against SDS 3.5.1 to 3.5.7:** all seven Module 1 tables already exist with the
  SDS columns, foreign keys with `ON DELETE CASCADE`, indexes, and uniqueness (email; one GitHub
  connection per user; repository name per user; version number per repository; one key per
  provider per user; at most one default key, partial unique index). Extra columns kept, each
  needed by the SRS: `github_connections.repository_count` (FR3.9; kept by decision on 18 Dec 2026 and added to SDS 3.5.4 in an updated copy),
  `provider_keys.status_reason` (E3.33), `password_reset_tokens.created_at`.
- **Gap fixed:** enumerated columns had no database CHECK constraints. Added for
  `users.theme`, `github_connections.account_type` and `status`, `provider_keys.provider` and
  `status`, and `repository_versions.version_number >= 1`
  (migration `7c1d2e3f4a5b`, revises `4bf28a766943`).
- **Gap fixed:** migrations were never tested (tests build the schema with `create_all`).
  `tests/test_schema.py` now migrates an empty database to head and compares it with the models
  (including CHECK names), downgrades to empty and upgrades again, and tests every Module 1
  constraint and the cascade on user deletion.
- **No new tables.** Settings stay as `users.theme` and `users.default_findings_filters` (SDS
  3.5.1); GitHub repository metadata is fetched live, not stored (SDS has no table for it).
- **Conventions confirmed (R6, R7):** Pydantic request/response models in routes, `ApiError`
  responses, service functions own transactions (`db.commit()` in the service or route that
  completes the action), `current_user` for authentication, ownership helpers for authorization,
  `logging.getLogger(__name__)` for logs.
- **Tests run:** `ruff check` and `ruff format --check` clean; `pytest`: 254 passed (244 before
  plus 10 new). `tests/test_schema.py` failed 4 tests before the migration and passes after it.
  Migration also applied to a populated local database (`ca_manual`) without errors.
- **Not run:** frontend suite (no frontend changes).

### P.6 Phase 3 record: authentication (29 Nov 2026)

- **Status:** complete. Verified by automated tests; not re-checked by hand on the live site.
- **Requirements:** FR1.1 to FR1.6, E1.1 to E1.6, FR2.1 to FR2.10, E2.1 to E2.12, logout
  (FR3.5, E3.7), SEC-3 (password hashes), SEC-5 (lockout), CI-6 (reset email over SMTP with
  STARTTLS).
- **Already correct and kept:** Argon2 hashing, case-insensitive unique email, generic login
  error with equal timing for unknown emails, 5-failure 15-minute lock, 256-bit session ids
  stored as SHA-256 hashes in HttpOnly SameSite=Lax cookies (Secure in production), a new
  session id on every login, 60-minute sliding idle expiry, logout ends the server session and
  clears the cookie, single-use 30-minute reset links with earlier links cancelled, reset ends
  every session and clears the lock, protected screens behind `RequireAuth`, session-expired
  redirect with "Your session has expired."
- **Fixed:**
  - `GET /api/analysis/rules` was the only data endpoint open without a session (FR2.4); it
    now requires one.
  - A blank login password counted as a failed attempt; it is now a form error ("Please enter
    your password.") on both sides and doesn't count toward the lock.
  - E1.5 notice now reads exactly "Account created.".
- **Files changed:** `backend/app/api/routes/projects.py`, `backend/app/schemas/auth.py`,
  `backend/tests/test_auth.py`, `frontend/src/pages/auth/LoginPage.tsx`,
  `frontend/src/pages/auth/RegisterPage.tsx`, `frontend/src/App.test.tsx`. No new files, no
  new dependencies, no schema change.
- **Tests added:** every API route is called anonymously and must answer 401 unless it is on the
  public list (register, login, recovery, GitHub callback, health), so a new route can't be left
  open; cookie flags and Secure in production; logout invalidates the old cookie; malformed and
  over-long registration bodies; the concurrent-duplicate path; blank password; email format;
  login after the lock ends; no lock extension while locked; unknown, weak and mismatched reset
  attempts; SMTP failure gives the same answer; no plain-text passwords or tokens stored.
  Frontend: E1.5, E1.2/E1.3 inline errors keeping values, E2.2, E2.4, E2.9, E3.7.
- **Results:** backend `ruff check`, `ruff format --check` clean, `pytest` 269 passed (254 + 15);
  frontend `oxlint` clean, `tsc -b` clean, `vite build` OK, `vitest` 70 passed (64 + 6). The
  two backend fixes were confirmed by running the new tests without them (2 failed).
- **Decisions:**
  - E2.9 recovery message follows the SRS wording; mockup MK2.2 shows a shorter variant
    ("…a reset link is on its way."). SRS wins on text.
  - Rate limiting is the SRS's per-account lockout (SEC-5). No IP-based limit was added; the
    SRS doesn't ask for one.
- **Known issues:**
  - Medium: for a registered email, forgot-password waits for the SMTP send,
    while an unknown email answers at once, so response time can hint that an account exists.
    Sending after the response isn't reliable on Vercel (PR #15). Possible fix: send through the
    worker queue once the worker is deployed.
  - Reset email delivery on production still unconfirmed (backlog).

### P.7 Phase 4 record: profile and account management (29 Nov 2026)

- **Status:** complete. Verified by automated tests; not re-checked by hand on the live site.
- **Requirements checked:** FR3.1 to FR3.4, FR3.6, FR3.7, E3.1 to E3.6, E3.8 to E3.10, mockups
  MK3.1 (Profile tab) and MK3.2 (Permissions card).
- **Already correct and kept:** profile view and edit; email change needs the current
  password; taken email refused; password change needs the current password, follows the
  password rule, must differ from the current one, keeps this session and ends the others;
  theme (Light, Dark, System) and default findings filters saved and applied; deletion needs
  the password and typed "DELETE", removes the user's rows (cascade), stored files and uploads,
  ends every session and clears the cookie; GitHub tab lists the requested and granted
  permissions (FR3.7).
- **Fixed:**
  - FR3.6: deletion is now refused (409 `work_running`, "Wait for running jobs to finish before
    deleting your account.") while a scan, fix generation, validation or Pull Request creation
    runs. Before, only scans and validations were checked. Fix generation uses the
    GENERATING status (a fix not updated for the scan time limit plus 10 minutes counts as
    stopped, as for scans). PR creation holds a per-user Postgres advisory transaction lock;
    deletion tries it without waiting. PR creation takes the lock before anything else and
    stops with 404 if the project was deleted while it waited. The running check comes before
    the password check.
  - E3.8: new `GET /api/me/running-jobs`; Delete Account calls it and shows the message at
    once, before the password step. The Danger zone text now names all four job types.
  - A simultaneous email change to a taken address answered 500; it now answers 409.
  - The Log In notices "Your session has expired." (E2.7) and "Your account has been deleted."
    never appeared: the sign-in guard's own redirect replaced the one carrying the notice.
    `AuthProvider.endSession(notice)` now passes the notice through `RequireAuth`.
- **Deviation:** MK3.1 Danger zone text says "scan or validation"; it now lists all four job
  types, as FR3.6 requires. SRS wins on behaviour.
- **Tests added:** backend 19 (no secrets in profile responses, invalid profile data, wrong
  current password leaves the password unchanged, settings persist across a new login, invalid
  filter rejected, profile and settings changes and deletion don't touch another user, all
  sessions end on deletion, projects removed, each of the four job types blocks deletion, a
  stale fix doesn't, running check before the password, another user's job doesn't block,
  both endpoints need a session, a PR request after a finished deletion stops with 404; that last
  one also passes without the lock-order change, so it guards the outcome rather than the race). Frontend 4 (password change success and wrong current
  password, E3.8 block, full deletion with the notice) and the E2.7 test now checks the notice.
- **Results:** backend `ruff check`, `ruff format --check` clean, `pytest` 288 passed (269 +
  19); frontend `oxlint` clean, `tsc -b` clean, `vite build` OK, `vitest` 74 passed (70 + 4).
  The notice fix was confirmed by the two notice tests failing before it.
- **Files changed:** see the registry. No new files, dependencies, tables or migrations.
- **Not in scope (unchanged):** GitHub App integration, repository management, ZIP uploads, LLM
  credentials.

### P.8 Phase 5 record: GitHub App authorization (29 Nov 2026)

- **Status:** complete in code and automated tests. **Not verified live:** the GitHub App isn't
  registered yet and no `GITHUB_APP_*` variable is set in Vercel, so no real installation was
  made.
- **Requirements:** FR3.7 to FR3.12, E3.11 to E3.18, SI-1.1, SI-1.2, SI-1.4, SEC-3, SDS 3.5.4 and
  the GitHub Connection state diagram (CONNECTED, INVALID), mockup MK3.2.
- **Already correct and kept:**
  - Separate from CodeAudit login: the App is authorized from a signed-in session, and no
    GitHub sign-in exists.
  - Connect returns the App's install URL, with a random state tied to the user in an HttpOnly
    cookie limited to `/api/github`.
  - The callback trusts no installation id from the URL: GitHub must confirm, with the user's
    one-time OAuth token, that this GitHub user can reach the installation. The token is used
    once and never stored.
  - Stored per SDS 3.5.4: installation id, account login and type, status, connected and last
    refreshed times, plus the repository count (FR3.9).
  - Installation tokens are fetched for each call and never stored. The App private key and
    client secret come only from environment variables.
  - The repository list is reloaded from GitHub on every Refresh (no webhooks); a failure keeps
    the last list.
  - Manage access opens the installation settings on GitHub in a new tab.
  - Revoke asks first, then removes the link; projects keep their history.
  - GitHub refusing the installation marks it INVALID and shows "GitHub authorization
    required" with the Authorize button.
  - Permissions shown and documented are exactly SI-1.4: Metadata read, Contents and Pull
    requests read and write.
- **Fixed:**
  - **Access to repositories not granted (security, high).** An installation token can read any
    public repository, so creating a project, listing branches or Pull Requests, the folder
    picker, scans and fix Pull Requests worked on public repositories the user never granted,
    and kept working on a repository after its grant was removed. Every operation now checks
    the installation's own repository list first (`github.ensure_repository`, matched by
    repository id once a project exists), including again in the worker before download.
  - **A missing repository ended the whole connection.** Any 403 or 404, even for one
    repository or branch, marked the connection INVALID. Now only a 401, or a 403 or 404 on the
    installation itself, does; a repository out of reach answers 409
    `repository_not_accessible`.
  - **Full scans after revoke** were queued and failed in the worker; Start Scan now refuses them
    at once ("GitHub authorization required.") (FR3.11).
  - **Wrong installation after the OAuth step.** When GitHub redirected without the OAuth code,
    the installation id was lost and the lowest-numbered installation the user could reach was
    linked. It is now kept in the state cookie.
  - **Owner approval pending** (`setup_action=request`) looped back to the install page; it now
    ends with "GitHub authorization was not completed."
  - REST API version header was 2022-11-28; SI-1.1 names 2026-03-10. Checked GitHub's published
    breaking changes for that version: none affect the endpoints or fields CodeAudit uses.
  - The connection card's repository count didn't follow Refresh; Authorize could be clicked
    twice; a failed revoke gave no message.
- **Decisions:**
  - Revoke removes CodeAudit's link only. It doesn't uninstall the App on GitHub, because an
    installation (for example an organization's) can be linked by several CodeAudit users;
    uninstalling is done on GitHub, as FR3.6 already says for account deletion.
  - No new connection statuses. The prompt's UI states map to existing ones: Not connected, a
    disabled Authorize button while redirecting (Connecting), Connected, "Refreshing…"
    (Synchronizing), the error alert (Error), INVALID (Revoked), and the refreshed count and
    list (Access changed). The SDS has only CONNECTED and INVALID.
  - No webhooks (SRS scope excludes them).
- **Tests:** backend 13 new tests: installation named by GitHub kept through OAuth, owner
  approval, another user's state refused, connection per user, refresh count and time, public
  repository not granted, removed repository blocks its project only, repository-level 404
  keeps the connection, revoke blocks scans and keeps projects, uninstall blocks scans, worker
  re-check, no token or secret in responses, redirects or logs, session required. The API
  version is asserted on every repository listing. Frontend 9 new tests for MK3.2 (E3.11,
  E3.12, FR3.9, FR3.10, FR3.12, E3.14 to E3.18). The access-check, OAuth-step,
  owner-approval and scan-start tests fail on the old code.
- **Results:** backend `ruff` clean, `pytest` 301 passed (288 + 13); frontend `oxlint`,
  `tsc -b`, `vite build` clean, `vitest` 83 passed (74 + 9).
- **Integration:** uses Phase 3 sessions (`current_user`, `get_auth`), Phase 4 settings screens;
  Repository Integration (`services/github.py`, `analysis/snapshot.py`) stays the only GitHub
  client. `require_github_repository` in `services/scans.py` is what later phases call before
  GitHub work. No schema change, no new dependency.
- **Known issues:** the access check adds one repository-list call (up to 100 repositories a
  page) to each GitHub operation; fine at the SRS limits, revisit if installations with
  thousands of repositories appear.

### P.9 Phase 6 record: repository management (29 Nov 2026)

- **Status:** complete in code and automated tests. Not checked by hand on the live site.
- **Requirements:** FE-3: FR3.12 to FR3.16, E3.15 to E3.18, E3.24; also FR3.20 ("Used by"),
  which shares the MK3.3 table. Mockups MK3.2 (GitHub repositories card) and MK3.3 (Local
  repositories card).
- **Screen decision:** the SRS and mockups place repository management in Profile and Settings,
  as the GitHub tab (MK3.2) and the Local Repositories tab (MK3.3). The prompt's suggested
  single page with tabs, cards, owner and description columns was not built: it would redesign
  approved mockups and duplicate both tabs. Both tabs already share one presentation (search
  box, table, Create Project action), and the source stays clear from the tab.
- **Already correct and kept:** GitHub list straight from the installation (Phase 5 access
  checks); manual Refresh with the error shown and the last list kept; search by name on both
  lists, over the user's own data only; local list with current version, upload date, size,
  Python file count and linked project; empty and no-match states; Create Project opens MK4.2
  with the repository preselected (`/projects/new?source=github&repo=…`,
  `?source=local&local=…`), and Module 2 re-checks ownership and GitHub access on submit.
- **Fixed:**
  - MK3.2: a repository already in one of the user's projects shows "In project" instead of
    Create Project (new `project` field, matched by GitHub repository id, own projects only).
    Rows show the repository name in monospace and visibility as a badge, as in the mockup.
  - FR3.20 / MK3.3: version history shows "Used by" (for example "Scans #5–#6") from the
    version each scan recorded (`scans.head_revision` = `vN`), replacing the Python files
    column the mockup doesn't have. No schema change.
- **Note:** creating a second project for a repository that is "In project" stays possible from
  Projects → New Project; the mockup only hides the button on this list, and the SRS sets no
  one-project limit for GitHub repositories.
- **Tests added:** backend 4 (scans per version across a new version, "In project" marking,
  another user's project not shown and their repositories not listed, handoff refuses another
  user's local repository). Frontend 7 (In project; local list details and linked project;
  Create Project only for unlinked, with preselect URL; Used by; search and no match; empty
  state; `usedBy` formatting). Existing tests updated for the new fields and the name column.
- **Results:** backend `ruff` clean, `pytest` 305 passed (301 + 4); frontend `oxlint`, `tsc -b`,
  `vite build` clean, `vitest` 90 passed (83 + 7).
- **Files:** see the registry. No new dependencies, tables or migrations; no upload, scan or
  analyser changes.
- **Known issues:** none new.

### P.10 Phase 7 record: local Python repository upload (29 Nov 2026)

- **Status:** complete in code and automated tests. Not checked by hand on the live site.
- **Requirements:** FE-4: FR3.17 to FR3.21, E3.19 to E3.26. Mockup MK3.3 (upload card,
  repository list, version history).
- **Already correct and kept:** ZIP only, 50 MB limit while streaming (1 MB chunks), uploads in
  parts for large files on Vercel; `inspect_archive` checks ZIP signature, entry count, path
  traversal (`..`, absolute, drive and backslash paths), symlinks and special files, encrypted
  entries, declared extracted size, CRC (`testzip`) and 1 to 500 `.py` files; `safe_extract`
  re-checks paths and counts real bytes. Nothing in an archive is executed or imported. Delete
  is refused while a project uses the repository (E3.26). MK3.3 card: drag and drop, Browse,
  name, progress, error with retry (file stays selected), success message, new version, delete
  confirmation, search.
- **Fixed:**
  - A new version overwrote the stored archive key before the database commit, so a failed
    commit could lose the previous version. Archives are now stored per version
    (`local/{user}/{repo}/vN.zip`, ids only, never the uploaded file name) and the previous key
    is deleted only after the new version is committed.
  - Parts of a rejected upload in parts were left in storage. They are now deleted when the
    assembled archive is rejected.
  - Two uploads with the same name at once could return 500 on the unique index; now 409
    `name_taken` with the field message.
  - Two new versions at once could take the same version number; the repository row is now
    locked while the version is added.
- **Not added:** a cancel button (MK3.3 has none); no scanning or analysis on upload.
- **Tests added:** backend 16 (rejected parts removed; previous archive kept until a new
  version is accepted; legacy `archive.zip` key replaced; file name never reaches storage;
  trimmed unique name; upload needs a session; backslash traversal x3; device entries;
  encrypted flag; understated header size; truncated archive; key assertions updated).
- **Results:** backend `ruff` clean, `pytest` 321 passed (305 + 16); frontend unchanged
  (`oxlint`, `tsc -b` clean, `vitest` 90 passed).
- **Files:** `api/routes/local_repositories.py`, `tests/test_local_repositories.py`,
  `tests/test_archives.py`. No new dependencies, tables or migrations. Existing archives under
  `archive.zip` keep working and are replaced on the next version.
- **Known issues:** abandoned parts that are never assembled still stay until the next upload
  (K, low).

### P.11 Phase 8 record: LLM provider credentials (29 Nov 2026)

- **Status:** complete in code and automated tests. Not checked against live provider APIs.
- **Requirements:** FE-5: FR3.22 to FR3.26, E3.27 to E3.33, SEC-3. Mockup MK3.4.
- **Conflicts with the prompt, resolved by SRS and mockup:** the prompt asks for a dedicated
  page and separate Save and Verify buttons. SRS E3.27 and MK3.4 put the providers in the AI
  Providers tab of Profile and Settings, and E3.28 checks the key as part of Save, so an
  unverified key is never stored. Kept as the tab with Save Key, Replace Key and Remove Key; the
  Verifying state is the Save button's "Checking…". Models are fixed per provider (FR3.22), so
  there is no model selection.
- **Already correct and kept:** three providers (Gemini, OpenAI, Anthropic) behind
  `llm/base.py` `LLMProvider`; Fernet encryption with `FERNET_KEY` from the environment
  (refuses to run in production without it; set in Vercel production and preview); only the
  last 4 characters returned; default only if Verified, moves to another Verified key on
  removal or when a key turns Invalid; data-sharing notice; Invalid state with "Replace this
  key to use it again." (E3.33); keys are per user and cascade on account deletion.
- **Fixed:**
  - A failed check showed the provider's own error text, which can echo part of the key.
    Every failure now has its own safe message and code: `key_rejected`, `quota_exceeded`,
    `model_unavailable` (422, no Retry), `rate_limited` (503), `provider_timeout` (504),
    `provider_unreachable` (502) with Retry. Adapters drop the provider's text on auth errors,
    so it is not stored in `llm_requests.error` either.
  - A 404 for CodeAudit's model was reported as a generic error; it is now
    `MODEL_UNAVAILABLE` (recorded as `OTHER_ERROR`, so no schema change).
  - Keys with spaces, line breaks or non-ASCII characters reached the provider request; they
    are now refused with the field message before any request.
  - Two saves at once could both insert a row or a default and return 500; key changes now
    lock the user row (after the provider check, so no lock is held during the network call).
  - Module 4 decrypted keys itself; it now calls `provider_keys.api_key_for`, which marks an
    unreadable key Invalid. `core/crypto.py` is used only by `provider_keys.py`.
  - Frontend: Retry was offered for every non-rejection error (including a used-up quota); it
    is now offered only for temporary failures. A failed default save replaced the whole tab
    with an error; it now shows under the default selector.
- **Tests added:** backend 13 (five failure kinds with no key or provider text in the
  response; failed replacement keeps the saved key; four malformed keys; key not in logs;
  `api_key_for` decrypts and marks unreadable keys Invalid; another user can't remove or
  default someone's key; session required; adapter 404 and auth-echo checks for OpenAI and
  Anthropic). Frontend 2 (Retry only for temporary failures with the key input masked; default
  error keeps the page).
- **Results:** backend `ruff` clean, `pytest` 334 passed (321 + 13); frontend `oxlint`,
  `tsc -b`, `vite build` clean, `vitest` 92 passed (90 + 2).
- **Files:** see the registry. No new dependencies, tables or migrations.
- **Known issues:** live provider checks not run (no real keys in this environment).

### P.12 Phase 9 record: Module 1 integration verification (29 Nov 2026)

- **Status:** complete. Module 1 (FE-1 to FE-5) verified working together with automated tests
  and a local browser run. Not verified live: GitHub App authorize, reset email delivery, real
  provider keys (need the owner's accounts).
- **Existing coverage confirmed:** 100+ Module 1 tests already covered each feature (auth 34,
  profile 27, GitHub 24, local repositories 20, provider keys 15). Phase 9 adds workflow-level
  tests that chain the features through the real API, and a single cross-user sweep.
- **Workflows tested (`tests/test_module1_integration.py`, all passed):**
  - A: register (doesn't sign in), log in, dashboard project list, profile, settings, log out,
    protected endpoints 401, settings persist after a new login.
  - B: forgot password, link from the outbox, link check, reset, old session ended, old
    password refused, new password works.
  - C (fake GitHub): connect, account linked, repository list, project from a repository,
    "In project" marking, access removed on GitHub blocks a new project (409), revoke blocks
    scans and keeps the project.
  - D: invalid ZIP rejected with nothing stored, upload, metadata (version 1, 1 Python file),
    list, project handoff, delete blocked while linked (E3.26), new version accepted.
  - E (fake providers): save, replace, list shows last 4 only, Module 4 reads the current key
    through `provider_keys.api_key_for`, ciphertext has no plaintext, remove clears default.
  - F: wrong password refused, deletion removes user, sessions, GitHub connection, local
    repositories, versions, projects, provider keys, reset tokens, stored archives and pending
    parts; old cookie 401, login refused, email reusable.
- **Cross-user (two users, every Module 1 endpoint that names a resource):** B sees only B's
  profile and settings; B has no GitHub connection or repositories through A's installation,
  and B's disconnect leaves A connected; B can't list, version, delete or start a project from
  A's local repository (404); A's upload ID is scoped to B's own storage, so B can't take over
  A's parts; B can't see, remove or default A's provider key. A's data is unchanged and A's
  upload still completes.
- **Browser run (Playwright, local API and Vite):** protected route redirects to login,
  register then login, reload keeps the session, ZIP upload shows the repository, Create
  Project opens `/projects/new?source=local&local=N`, AI Providers shows three cards, GitHub tab
  shows the not-configured state, logout asks for confirmation and ends the session. No page
  errors.
- **Defect found and fixed:** the 50 MB limit for uploads in parts was checked per upload ID, so
  a user could store more by sending parts under new IDs without starting an upload. The limit
  now covers all of the user's pending parts (`api/routes/uploads.py`). Regression test added.
- **Regression:** full backend 342 passed (334 + 8), frontend 92 passed; lint, types, format
  clean. Projects, scans, findings, fixes and validation suites unchanged and passing.
- **Not run:** live GitHub, SMTP and provider checks; Vercel preview (blocked by the Neon branch
  limit, see N).
- **Known issues:** abandoned parts still stay until the next upload (K, low; now bounded to
  50 MB per user).

### P.13 Phase 10 record: Module 1 security, QA and acceptance (29 Nov 2026)

- **Status:** Module 1 is complete in code and verified by automated tests. **Accepted by the
  owner on 5 Dec 2026**, who confirmed on production that the module works, which covers the live
  checks: reset email delivery (FR2.8, E2.9), the real GitHub App authorize round trip (FR3.8,
  E3.12, E3.13) and real provider keys (E3.28). No feature is missing.
- **Statuses used below:** Verified = automated tests exercise the behaviour and pass (GitHub,
  SMTP and providers replaced by fakes where needed). Implemented but not verified = code in
  place, the live path not exercised.

**Requirement verification matrix**

Backend test files are in `backend/tests/`. Frontend test files are under `frontend/src/`.
Integration means `test_module1_integration.py`.

| Requirement | Where | Evidence | Status |
| --- | --- | --- | --- |
| FR1.1 to FR1.4, E1.1 to E1.4 (registration fields, rules, duplicate, mismatch) | `schemas/auth.py`, `RegisterPage.tsx` | test_auth, App.test | Verified |
| FR1.5, E1.5 (account created, no sign-in, "Account created") | `api/routes/auth.py` | test_auth, integration A, App.test | Verified |
| FR1.6, E1.6, FR2.5, FR2.6, E2.8, FR2.10 (links between auth screens) | auth pages | App.test (Phase 10) | Verified |
| FR2.1 to FR2.3, E2.1 to E2.3, E2.5 (login, masked password, Projects) | `auth.py`, `LoginPage.tsx` | test_auth, integration A, App.test, browser run | Verified |
| E2.4 (5 failures, 15-minute block) | `auth.py` | test_auth lockout tests | Verified |
| FR2.4, E2.6 (protected screens) | `RequireAuth.tsx`, `current_user` | test_auth, integration A, App.test, browser run | Verified |
| E2.7 (60-minute inactivity) | `services/sessions.py` | test_auth, App.test | Verified |
| FR2.7, FR2.9, E2.10 to E2.12 (reset request, link, expired or used link, new password) | `auth.py`, reset pages | test_auth, integration B, App.test | Verified |
| FR2.8, E2.9 (email sent over an encrypted connection) | `services/email.py` | Outbox fake in test_auth; SMTP not exercised | Verified (owner live run, 5 Dec 2026) |
| FR3.1, FR3.2, E3.1 to E3.3 (profile) | `me.py`, `ProfileTab.tsx` | test_profile, App.test (Phase 10) | Verified |
| FR3.3, E3.4, E3.5 (password change) | `me.py` | test_profile, App.test | Verified |
| FR3.4, E3.6 (theme and default filters) | `me.py`, `ProfileTab.tsx` | test_profile, App.test (Phase 10) | Verified |
| FR3.5, E3.7 (log out with confirmation) | `AppLayout.tsx`, `ConfirmButton.tsx` | test_auth, App.test, browser run | Verified |
| FR3.6, E3.8 to E3.10 (account deletion, running-work block, wrong password) | `services/accounts.py` | test_profile, integration F, App.test (Phase 10) | Verified |
| FR3.7, E3.11 (permissions shown) | `GitHubTab.tsx` | GitHubTab.test | Verified |
| FR3.8, E3.12 (authorize and link the installation) | `github.py` routes and service | test_github with a fake GitHub, integration C; no live round trip | Verified (owner live run, 5 Dec 2026) |
| FR3.9 (account and repository count) | `GitHubTab.tsx` | test_github, GitHubTab.test | Verified |
| FR3.10, E3.13 (Manage Repository Access link) | `GitHubTab.tsx` | GitHubTab.test checks the link target; opening GitHub not exercised | Verified (owner live run, 5 Dec 2026) |
| FR3.11, E3.14 (revoke) | `github.py` | test_github, integration C, GitHubTab.test | Verified |
| FR3.12, FR3.14, E3.15, E3.16 (repository list, Refresh, access rejected) | `services/github.py` | test_github, test_projects, GitHubTab.test | Verified |
| FR3.13, E3.17 (search, "No repositories found") | repository tabs | GitHubTab.test, LocalReposTab.test, repositories.test | Verified |
| FR3.15, E3.18 (Create Project from a repository) | repository tabs, `projects.py` | test_projects, integration C and D, browser run | Verified |
| FR3.16, FR3.20, E3.24 (local list, versions, "Used by") | `local_repositories.py`, `LocalReposTab.tsx` | test_local_repositories, LocalReposTab.test | Verified |
| FR3.17, E3.19 to E3.22 (upload, checks, progress, rejection reasons, v1) | `local_repositories.py`, `uploads.py`, `services/archives.py` | test_archives, test_local_repositories, integration D, LocalReposTab.test, browser run | Verified |
| FR3.18 (progress, success or reason) | `LocalReposTab.tsx` | LocalReposTab.test | Verified |
| FR3.19, E3.23 (new version) | `local_repositories.py` | test_local_repositories, integration D | Verified |
| FR3.21, E3.25, E3.26 (delete; blocked when linked) | `local_repositories.py` | test_local_repositories, integration D, LocalReposTab.test | Verified |
| FR3.22, E3.27 (providers with status) | `AIProvidersTab.tsx` | test_ai_fixes, fixes.test | Verified |
| FR3.23, E3.28 to E3.30 (save with a test request; rejected; unreachable with Retry) | `services/provider_keys.py` | test_ai_fixes with fake providers, fixes.test; no real provider called | Verified (fakes and owner live run, 5 Dec 2026) |
| FR3.24, E3.31 (default provider) | `provider_keys.py` | test_ai_fixes, fixes.test | Verified |
| FR3.25, E3.32 (remove with confirmation, default cleared) | `provider_keys.py` | test_ai_fixes, integration E, fixes.test | Verified |
| FR3.26 (data-sharing notice) | `api/routes/ai.py`, `AIProvidersTab.tsx` | fixes.test | Verified |
| E3.33 (key fails later, marked Invalid) | `provider_keys.api_key_for`, `fixes/generator.py` | test_ai_fixes, fixes.test | Verified |

**Mockups (MK2.1 to MK3.4) compared at 1366 by 768 with Playwright screenshots against
`docs/design/mockups`.** These were fixed to match:
- Auth pages: logo row, page layout, card width, links below the card, green links.
- Sidebar: icons and Log Out.
- Profile: two-column fields, segmented theme control, filter chips.
- Local Repositories: drop zone, name and Upload on one row, search beside the heading,
  table fits at 1366 px, chevrons.
- GitHub: header actions, granted permission ticks, badges, avatar.
- AI Providers: provider icons.
- Dates shown as "21 Oct 2026".

These differences were kept on purpose because the SRS wins: E2.9 wording, E3.33 wording, the
model name shown on AI Providers (FR3.22), and the AI Fixes nav item, which the mockups don't
have. Minor differences left as they are: the GitHub repository list sits in a card, branch
badge colour, no icons inside search boxes or alerts. Layout below 1366 px isn't responsive,
which OE-2 and UI-8 allow (desktop only).

**Technology:** no dependency added in Phase 10. Everything runs on the stack in section C.
Fernet is used for keys and tokens, argon2 for passwords, and the existing React, Vite and
vitest tools for the frontend.

**Security review (checklists 10.1 to 10.4)**
- **10.1 Authentication:**
  - Cookies are HttpOnly and SameSite=Lax.
  - The session ID rotates on login.
  - Sessions end after 60 minutes of inactivity, on logout, and on a password reset.
  - Passwords are stored as argon2 hashes.
  - Lockout after 5 failures.
  - Reset tokens are single use and expire.
  - Unknown and known emails get the same reply.
  - The reset link is never logged in production (new test).
  - Unexpected errors return a plain 500 with no traceback, path or secret (new test).
- **10.2 Authorization:** two users, direct API calls on every Module 1 endpoint that names a
  resource (Phase 9 sweep). All return 404 or touch only the caller's own data.
- **10.3 ZIP archives:** these cases are all tested:
  - Valid archive accepted.
  - Not a ZIP, or corrupt.
  - No Python files.
  - Empty archive, or directories only (new).
  - Over 50 MB, uploaded or extracted.
  - Over 500 files.
  - Exactly 500 files accepted (new).
  - Path traversal and absolute paths.
  - Symlink, device and encrypted entries.
  - Python files that don't parse are accepted (new).
  - Duplicate name gives 409.
  - Storage failure leaves no rows or files (new).
  - Parts are capped at 50 MB per user.
- **10.4 Credentials:**
  - Provider keys and GitHub tokens are Fernet-encrypted.
  - Only the status and last four characters are returned.
  - Provider error text is never passed through.
  - The GitHub App private key and SMTP password come only from environment variables and are
    never returned or logged.
  - Decryption happens only in `provider_keys.py` and the GitHub service.
- **Open, low:** forgot-password has no rate limit, and its timing can hint that an account
  exists (both in K).

**Reliability:**
- Storage failure during upload, provider outage while saving a key, and GitHub rejecting
  access are all tested.
- Each one shows a message and changes nothing else.

**Performance (local, production build, `vite preview` with the local API):**
- PER-1: 20 logged-in users loading the five Module 1 pages 3 times each (300 loads): median
  0.72 s, p95 1.42 s, max 1.59 s. Target is 2 s.
- PER-3: validation and save took 23 ms once the last part arrived. Target is 5 s.
- Not measured on Vercel or with a 50 MB archive.

**Usability and accessibility (keyboard run with Playwright).** These all work:
- Register and Log In complete with the keyboard only.
- Tab order follows the layout.
- Focus is visible on every stop.

Two defects were found and fixed:
- A confirmation dropped focus to the page, and Esc did nothing. Now Cancel takes focus, and Esc
  cancels and returns focus (`ConfirmButton.tsx`, used by Log Out, Revoke, Remove key and
  Delete).
- The theme radio group had no arrow keys. Arrow keys now work, with one tab stop.

Both have tests. Contrast was not measured.

**Code quality:** removed the unused `.linklike` CSS class. No other dead code found in
Module 1 files.

**Tests (Phase 10 run):**
- Backend: 349 passed (342 + 7 new); ruff and format clean.
- Frontend: 99 passed (92 + 7 new); oxlint, tsc and build clean.

**Known issues:** the open rows in K (forgot-password rate limit and timing, abandoned upload
parts, the deletion check race) are all low or medium and out of the SRS's Module 1 scope, or
need the worker.

**Unverified requirements:** none after the owner's live run on 5 Dec 2026 (FR2.8, E2.9, FR3.8,
E3.12, E3.13, E3.28 to E3.30 were the live-only items).

**Blockers:**
- Vercel previews fail on the Neon branch limit (N).
- The live checks need the owner.

**What the next module can rely on:**
- `current_user` and the session cookie.
- `services/repositories.py` for the GitHub and local repository sources.
- `/projects/new?source=github|local` for the project handoff.
- `provider_keys.api_key_for` for Module 4.
- `ConfirmButton` for destructive actions.
- The user's default findings filters (`user.default_findings_filters`).

### P.14 Layered architecture refactor, Module 1 (8 Dec 2026)

The owner asked to move the project to a layered architecture, starting with Module 1 and the
rules ("Module 1 + rules now, rest later"). No behaviour, API path, table or dependency changed.

**Moves (git history kept):** `services/github.py` → `integrations/github.py`,
`services/email.py` → `integrations/email.py`, `services/archives.py` →
`integrations/archives.py`, `services/storage.py` → `repositories/storage.py`.
`services/repositories.py` was split into `services/local_repositories.py`,
`services/uploads.py`, `repositories/local_repositories.py` and `repositories/projects.py`.

**New repositories:** `users.py` (users, sessions, reset tokens, row lock, account advisory
lock), `projects.py`, `fixes.py`, `github_connections.py`, `local_repositories.py`,
`provider_keys.py`.

**New services:** `auth.py` (register, login, logout, recovery), `profile.py` (profile,
password, settings, deletion), `github_connections.py` (link installation, refresh, branches,
revoke, one `failure()` for GitHub errors used by projects and scans too),
`local_repositories.py`, `uploads.py`.

**Presentation:** routes `auth`, `me`, `github`, `local_repositories`, `uploads` and the new
`llm_providers` (provider-key routes split out of `ai.py`, same `/api/me/llm-providers` paths)
hold no queries or commits. Bodies moved to `schemas/github.py`, `schemas/local_repositories.py`,
`schemas/provider_keys.py`; cookie helpers to `api/cookies.py`.

**Other modules touched only to keep them working:** `analysis/orchestrator.py`,
`analysis/snapshot.py`, `analysis/pr_comments.py`, `services/scans.py`,
`services/deliveries.py` read the GitHub connection through
`repositories.github_connections.for_user` (engines no longer import Module 1 services);
`api/routes/projects.py` and `scans.py` use `services.github_connections`.

**Guard:** `tests/test_architecture.py` checks the R3 import table for every module, fails on
stale `LEGACY` entries, and checks that the Module 1 routes contain no query or transaction
calls. A deliberate violation in `routes/me.py` was tried and caught.

**What the next module can rely on (replaces the list at the end of P.13):**
- `current_user` and the session cookie (`api/deps.py`, `api/cookies.py`).
- `services/local_repositories.py` and `services/github_connections.py` for repository sources;
  engines use `repositories/github_connections.py` and `repositories/storage.py`.
- `integrations/github.py` for GitHub REST calls (engines and services only, never routes).
- `provider_keys.api_key_for` for Module 4.
- Module 8: the analyser is `analysis/analysers/static.py` (engine layer) and must pass
  `test_architecture.py`; its routes and services follow R3.

**Tests:** backend 353 passed; ruff and format clean. Frontend unchanged.

### P.15 Strict four-layer architecture, whole codebase (8 Dec 2026)

The owner's master prompt asked for one strict four-layer architecture across the backend and
frontend (Presentation → Business Logic → Persistence → Database), for all 13 modules, enforced
by tests. It replaces the P.14 layout. The audit is `docs/architecture/LAYERED_AUDIT.md`; the
result is described in `docs/architecture/LAYERED_ARCHITECTURE.md`. No API path, response
shape, table, migration or dependency changed: the OpenAPI document generated from the branch
is identical to the one from `main`, and `alembic check` is clean.

**Backend path map (old → new):** `api/routes/*` → `presentation/api/routers/*`; `schemas/*` →
`presentation/api/schemas/*`; `api/deps.py`, `api/cookies.py` → `presentation/dependencies/`;
`core/errors.py` (`ApiError`) → `business/exceptions/` (`BusinessError`, mapped to HTTP in
`presentation/exception_handlers/`); `core/db.py` → `persistence/database/session.py`;
`core/migrations.py` → `persistence/database/migrate.py`; `alembic/` →
`persistence/database/migrations/`; `core/security.py`, `core/crypto.py` → `persistence/security/`;
`models/` → `persistence/database/models/`; `repositories/` → `persistence/repositories/`
(`storage.py` → `persistence/storage/file_store.py`); `integrations/github.py`, `email.py`,
`archives.py` → `persistence/github/client.py`, `persistence/email/smtp.py`,
`persistence/filesystem/archives.py`; `llm/` → `persistence/llm/`; `ml/model.py`, `manifest.py`
→ `persistence/ml/` (manifest rules and the predictor → `business/services/analysis/ml_model.py`),
`ml/preprocess.py` → `business/services/analysis/ml_preprocess.py`; `analysis/tools.py` →
`persistence/static_tools/runner.py` (Radon, pycodestyle, Vulture calls →
`persistence/static_tools/libraries.py`); `analysis/rules.py`, `registry.py` → `business/rules/`;
`analysis/orchestrator.py` → `business/workflows/scan.py`; other `analysis/*` →
`business/services/analysis/`; `fixes/generator.py`, `validator.py` →
`business/workflows/fix_generation.py`, `fix_validation.py`; other `fixes/*` and
`services/fixes.py`, `validations.py`, `deliveries.py` → `business/services/fixes/`; the other
`services/*` → `business/services/<area>/`; `worker/` → `workers/` (tasks split into
`tasks/scans.py`, `fixes.py`, `system.py`); `pipeline/common.py`, `metrics.py` and the workflow
code of `dataset.py`, `train.py`, `evaluate.py` → `business/services/evaluation/`,
`persistence/filesystem/datasets.py`, `persistence/ml/training.py`.

**Frontend path map:** `pages/`, `components/`, `layouts/` → `presentation/…`;
`auth/RequireAuth.tsx` → `presentation/navigation/`; `api/*.ts` types →
`business/entities/`, calls → `persistence/api/endpoints/`, `api/client.ts` →
`persistence/api/clients/http.ts`; pages use `business/services/*`; `auth/auth.ts`,
`AuthProvider.tsx`, `theme/theme.ts` → `business/state/`; `theme/ThemeContext.tsx` →
`app/providers/ThemeProvider.tsx` (storage via `persistence/storage/preferences.ts`);
`components/useForm.ts`, `pages/project/settings/useTabSave.ts`, `pages/projects/project.ts` →
`business/hooks/`; `lib/diff.ts` → `business/rules/`; `lib/format.ts`, `lib/scans.ts` →
`presentation/components/format.ts`, `scanLabels.ts`; `App.tsx`, `main.tsx` →
`app/routes/AppRoutes.tsx`, `app/bootstrap/main.tsx`; `index.css` → `styles/`.

**How the layers talk:** business services receive a `UnitOfWork` and entity dataclasses;
repositories map ORM rows to entities; `DuplicateRecord` replaces `IntegrityError` in business
code; jobs go through `persistence/redis/jobs.dispatch` and worker tasks call the business
workflows; all lazy service-to-service imports are gone (the analyser registry lists the
analysers explicitly instead of registering them on import).

**Deviations from the prompt's template (structure only):** routers are in
`presentation/api/routers` without a `v1` folder, because the API has no version prefix (R6);
`core/logging.py` and `core/bootstrap.py` are not created (startup is `main.py`, logging uses
defaults); `persistence/security/` holds hashing and encryption; frontend `business/workflows`,
`persistence/api/mappers` and `assets` don't exist yet because nothing belongs there.

**Behaviour notes:** a scan that fails now keeps its warnings (they were lost on rollback
before); re-reading a fix suggestion during generation flushes pending changes first, so
cancelling several suggestions of one scan no longer drops all but the last.

**Guard:** `backend/tests/architecture/test_layers.py` (import rules for `app/` and
`pipeline/`, forbidden libraries per layer, no lazy or dynamic imports, migrations schema-only,
worker tasks hand over to business, a planted-violation self-test) and
`frontend/tests/architecture/layers.test.ts`. Both run in CI as "Layered architecture rules".
The first run caught the ML manifest and predictor importing business from persistence, which
was fixed.

**Verification:** backend 382 passed; ruff and format clean; `alembic check` clean. Frontend 103
passed; oxlint, tsc and build clean. The API and the Celery worker start; a registered user
uploaded a repository and a STATIC + SE_STANDARDS scan completed through Redis and the worker
with 3 findings. The three M10 scripts ran end to end on a tiny local model.

**What the next module can rely on (replaces the lists in P.13 and P.14):**
- `presentation/dependencies/auth.current_user` and `database.get_uow` in routers.
- `business/services/projects/projects.owned_project` for ownership; `BusinessError` for errors.
- `business/services/repositories/local_repositories` and `github_connections` for repository
  sources; `business/services/analysis/snapshot.prepare` for a workspace.
- `persistence/github/client.py` for GitHub REST calls (business only).
- `business/services/profile/provider_keys.api_key_for` for Module 4.
- Module 8: rule logic in `business/services/analysis/analysers/static.py` and `_ast_checks.py`;
  tool processes in `persistence/static_tools/runner.py`.

#### P.15 review follow-up (9 Dec 2026)

The owner reviewed the structure document. Changes on the same branch:

- Module numbers corrected in docstrings: Architecture Conformance is M11, SE Standards is M12.
- `presentation/api/schemas/github.py` no longer imports the GitHub business service; the
  router passes `configured`, `permissions` and `manage_url` in.
- Frontend `app/` may no longer import persistence; the theme goes through
  `business/services/preferences.ts`.
- New architecture tests: business does no direct file I/O; schemas never import business
  service modules or functions. Both have planted-violation self-tests.
- New test that detect-secrets reports the fixture's hardcoded key (CA-SEC-004).
- New `docs/architecture/MODULE_LAYER_MAPPING.md` (13 modules by layer, SDS 3.5 schema check,
  recorded deviations) and `AGENTS.md`. `LAYERED_ARCHITECTURE.md` now states that the database
  layer is PostgreSQL rather than a code package, and lists every approved exception.
- `pr_comments` (owner's decision, 9 Dec 2026): nullable `github_comment_id` for an inline
  review comment and nullable `github_review_id` for a finding listed in the review body;
  exactly one is set (check constraint, `NOT VALID` so rows from before the migration are
  kept). If GitHub rejects the inline positions, all findings go into one plain PR comment
  and store that comment's id. The SDS update (3.5.17, the Figure 3.16 text and diagram
  source) is in `SDS/Update 2026-12-09 pr_comments/` in the project files.

## O. Next tasks

1. Module 1 accepted (5 Dec 2026); nothing left for it.
2. Cross-account tests for the remaining modules' endpoints (SEC-1: scans, findings, fixes,
   validations, deliveries).
3. Seeded 2,000-finding benchmark for filter, sort and export (PER-2, PER-6).
4. UI-6 notifications and Esc on the remaining dialogs (UI-7).
5. Module 8 (Static Analysis Engine) work, following R3 and LAYERED_ARCHITECTURE.md: rule
   logic in `business/services/analysis/analysers/static.py` and `_ast_checks.py`, tool
   execution in `persistence/static_tools/runner.py`. Module 1's interfaces are listed in P.15.
