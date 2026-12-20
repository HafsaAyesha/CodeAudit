# CodeAudit testing suite (30% integration)

This page describes how the automated tests are organised for the four modules in the 30%
integration, what each category means, how to run each part, and where every older test file
went. Browser end-to-end details (Docker stack, safety checks) are in [e2e.md](e2e.md).

Modules in scope:

| Id | Module | Folder name |
| --- | --- | --- |
| M1 | Authentication (and profile, the rest of SRS Module 1) | `authentication` |
| M5 | Repository Parser and Indexer (worker) | `repository_parser` |
| M6 | Repository Integration: ZIP validation, versions and snapshots, implemented GitHub functions (API and worker) | `repository_integration` |
| M8 | Static Analysis | `static_analysis` |

Not in scope and not tested as part of it: ML classification (M9), architecture conformance
(M11), software engineering standards (M12) and LLM-assisted fixes (M4). Their existing tests
were kept, unchanged, under `outside_scope/` and still run in CI.

## Categories

| Category | What belongs here |
| --- | --- |
| `unit` | One function, class or component on its own: no API call and no other module. Backend unit tests may still use the session database fixture that every test gets. |
| `functional` | One module's features through its public surface (the FastAPI routes, or a page in the browser DOM), checked against the SRS functional requirements. |
| `business_rules` | The SRS rules and constraints a module must enforce: password and lockout rules, session expiry, access control (SEC-1), archive limits, no leaked credentials, no repository code run (CON-3), reliability rules, the rule catalogue and severities, and performance or evaluation targets (PER-5, BO-3). |
| `integration` | Two or more modules or layers working together: API to database schema, API to worker to parser, M5 index to M8 STATIC to the scan pipeline, a page with its real endpoint and only HTTP mocked. |
| `e2e` (Playwright) | The real frontend against the real API, worker, PostgreSQL and Redis in Docker. Kept apart from the four categories. |

Each test lives in exactly one category. Files that mixed categories were split by test, with
test names unchanged, so requirement IDs in test names and docstrings still trace.

## Folder structure

Backend tests stay inside `backend/` and frontend tests inside `frontend/`, because each side has
its own toolchain (uv and PyTest; npm, Vitest and Playwright). Below each, the layout is
`tests/{unit,functional,business_rules,integration}/{module}/`. No empty folders were created:
M5 has no API or page, so it has no functional folder and no frontend folders.

```
backend/tests/
├── conftest.py                      shared fixtures (database, client, register/login helpers)
├── support/analysers.py             analyser helpers moved out of a test module
├── fixtures/sample_repo/            repository used by the analyser tests
├── architecture/                    layer rules (unchanged; run first in CI)
├── unit/
│   ├── authentication/              test_credentials.py (new)
│   ├── repository_parser/           index model, saved index, file store, index basics
│   ├── repository_integration/      GitHub client errors, retries and PR listing, change set, workspace
│   └── static_analysis/             STATIC on the sample repo, AST rules, flow, control flow, engine, tool runner
├── functional/
│   ├── authentication/              auth flows, email verification, profile
│   ├── repository_integration/      GitHub connection, local repositories, uploads
│   └── static_analysis/             tool output handling, unanalysed files
├── business_rules/
│   ├── authentication/              auth rules
│   ├── repository_parser/           Python 3.12 grammar (OE-10)
│   ├── repository_integration/      archive rules, cross-account, credentials, isolation, reliability
│   └── static_analysis/             catalogue, Bandit roles, M8/M12 ownership, redaction, PER-5, BO-3
├── integration/
│   ├── authentication/              Module 1 workflows A to F, database schema and migrations
│   ├── repository_parser/           saved index in scans, indexing inside the scan worker
│   ├── repository_integration/      end to end, snapshot split, workspaces
│   └── static_analysis/             STATIC in the scan pipeline and in fix validation
└── outside_scope/{unit,integration}/  other modules, unchanged

frontend/tests/
├── architecture/layers.test.ts      layer rules (unchanged)
├── unit/
│   ├── authentication/              require-auth.test.tsx (new)
│   ├── repository_integration/      upload-endpoint.test.ts
│   └── static_analysis/             findings-endpoint.test.ts (new)
├── functional/
│   ├── authentication/              auth-pages, profile-account
│   ├── repository_integration/      github-tab, local-repos-tab
│   └── static_analysis/             findings-presentation
├── business_rules/
│   ├── authentication/              password-rules, auth-form-rules
│   └── repository_integration/      upload-prechecks (new)
├── integration/
│   ├── authentication/              auth-routing
│   ├── repository_integration/      local-upload-flow (new)
│   └── static_analysis/             findings-flow (new)
├── outside_scope/                   projects, scans, AI fixes, dashboard/triage/export
└── e2e/                             Playwright
    ├── authentication/              app.spec.ts (smoke), e2e-01-authentication.spec.ts
    ├── repository_integration/      e2e-02-repository-upload.spec.ts, e2e-05-version-comparison.spec.ts
    ├── static_analysis/             e2e-03-scan-and-findings.spec.ts, e2e-06-rule-configuration.spec.ts
    ├── outside_scope/               e2e-04-triage-and-export.spec.ts (tagged @outside-30-scope)
    ├── support/  fixtures/  global-setup.ts   unchanged
```

## Coverage by module

Counts are PyTest collected cases (parametrised cases counted separately) and Vitest `it` blocks.

| Module | Area | Backend | Frontend | E2E |
| --- | --- | --- | --- | --- |
| M1 | Registration, email verification, login, logout, password reset | functional `test_auth_flows.py`, `test_email_verification.py`; integration `test_module1_integration.py` (workflows A, B) | functional `auth-pages`; integration `auth-routing` | E2E-01 |
| M1 | Invalid credentials and validation | business rules `test_auth_rules.py`; unit `test_credentials.py` (password and name rules, request bodies) | business rules `auth-form-rules`, `password-rules` | E2E-01 (wrong password) |
| M1 | Access control and sessions | business rules `test_auth_rules.py` (every route refuses anonymous calls, 60-minute idle expiry, cookie flags); integration cross-user checks | unit `require-auth` (RequireAuth, GuestOnly); integration `auth-routing` (redirects, session end) | E2E-01, smoke |
| M1 | Profile and account | functional `test_profile.py` | functional `profile-account` | - |
| M1 | Database integration | integration `test_schema.py` (migrations equal models, M1 constraints), `test_module1_integration.py` | - | - |
| M5 | Parsing, syntax errors, unsupported syntax and encodings | unit `test_repository_index.py`, `test_index_basics.py`; business rules `test_index_grammar.py` | no UI | - |
| M5 | Index and file metadata, saved index | unit `test_repository_index.py`, `test_saved_index.py`, `test_file_store.py`; integration `test_saved_index.py` | no UI | - |
| M5 | Parser to indexer to analysers; worker failures | integration `test_indexing_in_scans.py` (parse warnings, nothing parses, exclusions, shared read-only index, indexing stage, timeout while indexing) | no UI | E2E-03 (real worker) |
| M6 | ZIP validation and rejection | business rules `test_archives.py`; functional `test_local_repositories.py`, `test_m6_uploads.py` | business rules `upload-prechecks`; functional `local-repos-tab` | E2E-02 |
| M6 | Valid upload, upload in parts | functional `test_local_repositories.py` | unit `upload-endpoint`; integration `local-upload-flow` | E2E-02 |
| M6 | Versions and snapshots | functional `test_m6_uploads.py`; integration `test_m6_snapshot_split.py`, `test_m6_end_to_end.py` | functional `local-repos-tab` | E2E-05 |
| M6 | GitHub (connection, repositories, branches, retries, PR list) | unit `test_github_*.py`, `test_changes.py`; functional `test_github.py`; business rules `test_m6_credentials.py`, `test_m6_reliability.py`, `test_m6_cross_account.py` | functional `github-tab` | none (GitHub is off in the E2E stack) |
| M6 | API to worker to parser | integration `test_m6_end_to_end.py`, `test_m6_workspaces.py` | - | E2E-03 |
| M6 | Temporary files and cleanup | unit `test_workspace.py`; integration `test_m6_workspaces.py`; business rules `test_m6_isolation.py` | - | - |
| M8 | Analyser functions and rule detection | unit `test_static_*.py`, `test_phase12_corrections.py`, `test_static_analyser.py` | - | E2E-03 |
| M8 | Findings, severities and rule ids | business rules `test_static_catalogue.py`, `test_bandit_roles.py`, `test_m8_m12_ownership.py`; unit `test_static_rule_matrix.py`, `test_static_sources.py` | functional `findings-presentation` | E2E-03, E2E-06 |
| M8 | Supported and unsupported code, tool output | functional `test_static_tool_output.py`, `test_static_unanalysed_files.py`; unit `test_tool_runner.py` | - | - |
| M8 | Execution and persistence | integration `test_static_pipeline.py`, `test_static_integration.py` | unit `findings-endpoint`; integration `findings-flow` | E2E-03 |
| M8 | Redaction, performance, evaluation | business rules `test_redaction.py`, `test_per5_benchmark.py`, `test_bo3_evaluation.py` | - | - |

### Counts

Backend (PyTest cases; files in brackets). New tests are only in `unit/authentication`.

| Category | M1 | M5 | M6 | M8 | Total |
| --- | --- | --- | --- | --- | --- |
| unit | 33 new [1] | 111 [4] | 118 [5] | 706 [11] | 968 |
| functional | 44 [3] | - | 110 [3] | 71 [2] | 225 |
| business_rules | 24 [1] | 7 [1] | 113 [5] | 120 [6] | 264 |
| integration | 21 [2] | 57 [2] | 30 [3] | 30 [2] | 138 |
| In scope | 122 | 175 | 371 | 927 | 1,595 |

Plus `outside_scope` 296 and `architecture` 54. These counts are after the Chapter 5 pruning
(4 backend duplicates removed from 1,599; see "Duplicates removed" below).

Frontend (Vitest tests; new in brackets):

| Category | M1 | M6 | M8 | Total |
| --- | --- | --- | --- | --- |
| unit | 7 (7 new) | 2 | 3 (3 new) | 12 |
| functional | 19 | 26 | 6 | 51 |
| business_rules | 9 | 6 | - | 15 |
| integration | 6 | 4 (4 new) | 3 (3 new) | 13 |
| In scope | 41 | 38 | 12 | 91 |

Plus `outside_scope` 51 and `architecture` 4. These counts are after the Chapter 5 pruning
(5 duplicates removed and 1 test moved, from 95).

Playwright: 7 specs (the six E2E tests and the smoke test), unchanged except that each spec's
`./support/` imports became `../support/` and E2E-04 has the `@outside-30-scope` tag.

## Running each part

Backend, from `backend/` (needs the PostgreSQL test database from `conftest.py`):

```bash
uv run pytest                                   # everything, as CI runs it
uv run pytest tests/architecture                # layer rules
uv run pytest tests/unit
uv run pytest tests/functional
uv run pytest tests/business_rules
uv run pytest tests/integration
uv run pytest tests/*/authentication            # one module across categories (M1)
uv run pytest tests/*/repository_parser         # M5
uv run pytest tests/*/repository_integration    # M6
uv run pytest tests/*/static_analysis           # M8
uv run pytest tests/unit tests/functional tests/business_rules tests/integration   # the 30% scope only
uv run pytest tests/outside_scope
```

Frontend, from `frontend/`:

```bash
npm test                          # every Vitest suite, as CI runs it
npx vitest run tests/architecture
npm run test:unit
npm run test:functional
npm run test:business-rules
npm run test:integration
npm run test:outside-scope
npx vitest run authentication     # one module (path filter): authentication, repository_integration, static_analysis
```

Playwright, from `frontend/` (start the isolated stack first, see [e2e.md](e2e.md)):

```bash
npm run e2e:up
npm run test:e2e                  # all seven specs
npm run test:e2e:scope            # without E2E-04
npx playwright test tests/e2e/authentication     # one module
npm run e2e:down
```

## Configuration changes

- PyTest: none needed. `testpaths = ["tests"]` already finds every folder; each new folder has
  an `__init__.py` so test files with the same name in two folders (for example the unit and
  integration `test_saved_index.py`) stay distinct. Cross-file imports were updated to the new
  module paths, and `Path(__file__).parents[n]` was raised by one where a file moved one level
  down.
- Vitest: none needed in `vite.config.ts`. Its default pattern finds `tests/**`, and
  `tests/e2e/**` stays excluded. The moved files' relative imports and `vi.mock` paths were
  rewritten to point at the same modules under `src/`.
- TypeScript: the moved suites were type-checked as part of `src/` (tsconfig.app.json). They now
  sit in `tests/`, which tsconfig.node.json covered with Node types only, so a new
  `tsconfig.test.json` (the same options as tsconfig.app.json) type-checks them, and
  tsconfig.node.json now lists only `tests/e2e` and `tests/architecture`. `npm run build` still
  type-checks every test file.
- package.json: new `test:unit`, `test:functional`, `test:business-rules`, `test:integration`,
  `test:outside-scope` and `test:e2e:scope` scripts. Existing scripts are unchanged.
- Playwright: `playwright.config.ts`, `docker-compose.e2e.yml`, `global-setup.ts`, the support
  helpers, the fixtures and every `e2e:*` script are unchanged. `testDir: './tests/e2e'` finds the
  specs in their module folders. Specs now run in path order (authentication, outside_scope,
  repository_integration, static_analysis); each test registers its own user, so order does not
  matter.
- CI (`.github/workflows/ci.yml`) and AGENTS.md: unchanged; `tests/architecture` kept its path.

## Duplicates removed (Chapter 5 refinement)

The reorganisation itself deleted nothing. A later conservative pruning pass removed only tests whose
checks were already made, in full, by another test:

| Removed test | Covered by |
|---|---|
| `backend/tests/unit/repository_parser/test_index_basics.py::test_module_names` | parametrised `test_repository_index.py::test_module_names` |
| `backend/tests/unit/static_analysis/test_static_engine.py::test_exception_during_acquisition` | `test_static_rel003.py::test_exception_during_acquisition` and `::test_limit_none_guarded_close_is_reported` |
| `backend/tests/functional/repository_integration/test_github.py::test_connection_belongs_to_its_user_only` | `business_rules/repository_integration/test_m6_cross_account.py` (connection, repositories and revoke checks for a second user) |
| `backend/tests/functional/repository_integration/test_local_repositories.py::test_users_cannot_see_or_touch_each_others_repositories` | `test_m6_cross_account.py` (list, add version and delete checks for a second user) |
| `frontend/tests/functional/repository_integration/settings-repositories.test.tsx` (whole file, 5 tests) | `github-tab.test.tsx` and `local-repos-tab.test.tsx`; its one unique check (E3.19, a non-zip file is refused) moved to `business_rules/repository_integration/upload-prechecks.test.tsx` |

Documented automated tests carry an `ATC-xx` ID in their docstring (Python) or a `// ATC-xx`
comment above the test (TypeScript); Chapter 5 of the SDS uses the same IDs.

## Remaining coverage gaps

- M5 Python file discovery is done by Module 7's target selection
  (`services/scans/targets.py`), so its tests stay in `outside_scope/unit/test_targets.py`;
  M5's `build_index` indexes only the files it is given (`test_build_index_reads_only_the_files_it_is_given`).
- M5 and M6 worker behaviour is tested with the scan run inline in the test process. Only the
  Playwright E2E tests use a real Celery worker.
- M6 GitHub is tested against a fake GitHub API (backend) and mocked endpoints (frontend). There
  is no E2E test of a GitHub project because GitHub is switched off in the E2E stack.
- M8 severity overrides and disabled rules inside a scan are tested in Module 7's
  `outside_scope/integration/test_scans.py` (`test_disabled_rule_is_not_reported_and_does_not_fix`,
  `test_severity_override_applies`) and by E2E-06; the settings page that changes them is M2.
- M8 has no frontend business-rules tests: its rules are enforced on the server, and the rule
  settings page belongs to Module 2.
- The findings page belongs to Module 13 in the module mapping. Only its presentation of findings
  is counted for M8; triage, export, AI-fix requests and ML evidence are under `outside_scope`.

## Old path to new path

Backend (`backend/` prefix left out):

| Old | New | Change |
| --- | --- | --- |
| `tests/e2e/test_module1_integration.py` | `tests/integration/authentication/test_module1_integration.py` | Moved |
| `tests/integration/test_ai_fixes.py` | `tests/outside_scope/integration/test_ai_fixes.py` | Moved |
| `tests/integration/test_analyser_isolation.py` | `tests/outside_scope/integration/test_analyser_isolation.py` | Moved |
| `tests/integration/test_auth.py` | tests/functional/authentication/test_auth_flows.py (10) and tests/business_rules/authentication/test_auth_rules.py (24) | Split |
| `tests/integration/test_cross_account.py` | `tests/outside_scope/integration/test_cross_account.py` | Moved |
| `tests/integration/test_diff_scans.py` | `tests/outside_scope/integration/test_diff_scans.py` | Moved |
| `tests/integration/test_email_verification.py` | `tests/functional/authentication/test_email_verification.py` | Moved (added on main by PR 91) |
| `tests/integration/test_findings.py` | `tests/outside_scope/integration/test_findings.py` | Moved |
| `tests/integration/test_github.py` | `tests/functional/repository_integration/test_github.py` | Moved |
| `tests/integration/test_health.py` | `tests/outside_scope/integration/test_health.py` | Moved |
| `tests/integration/test_llm_credentials.py` | `tests/outside_scope/integration/test_llm_credentials.py` | Moved |
| `tests/integration/test_llm_outage.py` | `tests/outside_scope/integration/test_llm_outage.py` | Moved |
| `tests/integration/test_local_repositories.py` | `tests/functional/repository_integration/test_local_repositories.py` | Moved |
| `tests/integration/test_m6_credentials.py` | `tests/business_rules/repository_integration/test_m6_credentials.py` | Moved |
| `tests/integration/test_local_llm.py` | `tests/outside_scope/integration/test_local_llm.py` | Moved (added on main by PR 98) |
| `tests/integration/test_m6_cross_account.py` | `tests/business_rules/repository_integration/test_m6_cross_account.py` | Moved |
| `tests/integration/test_m6_end_to_end.py` | `tests/integration/repository_integration/test_m6_end_to_end.py` | Moved |
| `tests/integration/test_m6_isolation.py` | `tests/business_rules/repository_integration/test_m6_isolation.py` | Moved |
| `tests/integration/test_m6_reliability.py` | `tests/business_rules/repository_integration/test_m6_reliability.py` | Moved |
| `tests/integration/test_m6_snapshot_split.py` | `tests/integration/repository_integration/test_m6_snapshot_split.py` | Moved |
| `tests/integration/test_m6_uploads.py` | `tests/functional/repository_integration/test_m6_uploads.py` | Moved |
| `tests/integration/test_m6_workspaces.py` | `tests/integration/repository_integration/test_m6_workspaces.py` | Moved |
| `tests/integration/test_m6_write_retries.py` | `tests/outside_scope/integration/test_m6_write_retries.py` | Moved |
| `tests/integration/test_ml.py` | `tests/outside_scope/integration/test_ml.py` | Moved |
| `tests/integration/test_profile.py` | `tests/functional/authentication/test_profile.py` | Moved |
| `tests/integration/test_projects.py` | `tests/outside_scope/integration/test_projects.py` | Moved |
| `tests/integration/test_saved_index.py` | `tests/integration/repository_parser/test_saved_index.py` | Moved |
| `tests/integration/test_scans.py` | `tests/outside_scope/integration/test_scans.py` | Moved |
| `tests/integration/test_scans.py (3 M5 tests)` | tests/unit/repository_parser/test_index_basics.py | Split |
| `tests/integration/test_scans.py (6 M5 tests)` | tests/integration/repository_parser/test_indexing_in_scans.py | Split |
| `tests/integration/test_schema.py` | `tests/integration/authentication/test_schema.py` | Moved |
| `tests/integration/test_static_integration.py` | `tests/integration/static_analysis/test_static_integration.py` | Moved |
| `tests/integration/test_static_pipeline.py` | `tests/integration/static_analysis/test_static_pipeline.py` | Moved |
| `tests/integration/test_static_tool_output.py` | `tests/functional/static_analysis/test_static_tool_output.py` | Moved |
| `tests/integration/test_static_unanalysed_files.py` | `tests/functional/static_analysis/test_static_unanalysed_files.py` | Moved |
| `tests/integration/test_validation.py` | `tests/outside_scope/integration/test_validation.py` | Moved |
| `tests/unit/test_analysers.py` | tests/unit/static_analysis/test_static_analyser.py (STATIC, 9 tests), tests/outside_scope/unit/test_analysers_architecture_se.py (registry, ARCHITECTURE, SE_STANDARDS, 11 tests); helpers to tests/support/analysers.py | Split |
| `tests/unit/test_archives.py` | `tests/business_rules/repository_integration/test_archives.py` | Moved |
| `tests/unit/test_bandit_roles.py` | `tests/business_rules/static_analysis/test_bandit_roles.py` | Moved |
| `tests/unit/test_bo3_evaluation.py` | `tests/business_rules/static_analysis/test_bo3_evaluation.py` | Moved |
| `tests/unit/test_changes.py` | `tests/unit/repository_integration/test_changes.py` | Moved |
| `tests/unit/test_committed_credentials.py` | `tests/outside_scope/unit/test_committed_credentials.py` | Moved |
| `tests/unit/test_config.py` | `tests/outside_scope/unit/test_config.py` | Moved |
| `tests/unit/test_file_store.py` | `tests/unit/repository_parser/test_file_store.py` | Moved |
| `tests/unit/test_github_errors.py` | `tests/unit/repository_integration/test_github_errors.py` | Moved |
| `tests/unit/test_github_pull_list.py` | `tests/unit/repository_integration/test_github_pull_list.py` | Moved |
| `tests/unit/test_github_retry.py` | `tests/unit/repository_integration/test_github_retry.py` | Moved |
| `tests/unit/test_index_grammar.py` | `tests/business_rules/repository_parser/test_index_grammar.py` | Moved |
| `tests/unit/test_llm_key_removal.py` | `tests/outside_scope/unit/test_llm_key_removal.py` | Moved |
| `tests/unit/test_m8_m12_ownership.py` | `tests/business_rules/static_analysis/test_m8_m12_ownership.py` | Moved |
| `tests/unit/test_per5_benchmark.py` | `tests/business_rules/static_analysis/test_per5_benchmark.py` | Moved |
| `tests/unit/test_phase12_corrections.py` | `tests/unit/static_analysis/test_phase12_corrections.py` | Moved |
| `tests/unit/test_redaction.py` | `tests/business_rules/static_analysis/test_redaction.py` | Moved |
| `tests/unit/test_repository_index.py` | `tests/unit/repository_parser/test_repository_index.py` | Moved |
| `tests/unit/test_saved_index.py` | `tests/unit/repository_parser/test_saved_index.py` | Moved |
| `tests/unit/test_static_ast_rules.py` | `tests/unit/static_analysis/test_static_ast_rules.py` | Moved |
| `tests/unit/test_static_bug008.py` | `tests/unit/static_analysis/test_static_bug008.py` | Moved |
| `tests/unit/test_static_catalogue.py` | `tests/business_rules/static_analysis/test_static_catalogue.py` | Moved |
| `tests/unit/test_static_controlflow.py` | `tests/unit/static_analysis/test_static_controlflow.py` | Moved |
| `tests/unit/test_static_engine.py` | `tests/unit/static_analysis/test_static_engine.py` | Moved |
| `tests/unit/test_static_flow.py` | `tests/unit/static_analysis/test_static_flow.py` | Moved |
| `tests/unit/test_static_rel003.py` | `tests/unit/static_analysis/test_static_rel003.py` | Moved |
| `tests/unit/test_static_rule_matrix.py` | `tests/unit/static_analysis/test_static_rule_matrix.py` | Moved |
| `tests/unit/test_static_sources.py` | `tests/unit/static_analysis/test_static_sources.py` | Moved |
| `tests/unit/test_targets.py` | `tests/outside_scope/unit/test_targets.py` | Moved |
| `tests/unit/test_tool_runner.py` | `tests/unit/static_analysis/test_tool_runner.py` | Moved |
| `tests/unit/test_workspace.py` | `tests/unit/repository_integration/test_workspace.py` | Moved |

Frontend (`frontend/` prefix left out):

| Old | New | Change |
| --- | --- | --- |
| `src/app/routes/AppRoutes.test.tsx` | `tests/integration/authentication/auth-routing.test.tsx` (6), `tests/functional/authentication/auth-pages.test.tsx` (8), `tests/functional/authentication/profile-account.test.tsx` (11, with the sidebar tests added later on main), `tests/business_rules/authentication/auth-form-rules.test.tsx` (7) | Split |
| `src/business/rules/password.test.ts` | `tests/business_rules/authentication/password-rules.test.ts` | Moved |
| `src/persistence/api/endpoints/repositories.test.ts` | `tests/unit/repository_integration/upload-endpoint.test.ts` | Moved |
| `src/presentation/pages/settings/GitHubTab.test.tsx` | `tests/functional/repository_integration/github-tab.test.tsx` | Moved |
| `src/presentation/pages/settings/LocalReposTab.test.tsx` | `tests/functional/repository_integration/local-repos-tab.test.tsx` | Moved |
| `src/presentation/pages/settings/repositories.test.tsx` | `tests/functional/repository_integration/settings-repositories.test.tsx` | Moved, later removed as a duplicate (see above) |
| `src/presentation/pages/project/findings/findings.test.tsx` | `tests/functional/static_analysis/findings-presentation.test.tsx` (6), `tests/outside_scope/findings-dashboard-triage.test.tsx` (10) | Split |
| `src/presentation/pages/project/projects.test.tsx` | `tests/outside_scope/project-configuration.test.tsx` | Moved |
| `src/presentation/pages/project/scans/scans.test.tsx` | `tests/outside_scope/scans.test.tsx` | Moved |
| `src/presentation/pages/project/fixes/fixes.test.tsx` | `tests/outside_scope/ai-fixes.test.tsx` | Moved |
| `tests/e2e/app.spec.ts` | `tests/e2e/authentication/app.spec.ts` | Moved |
| `tests/e2e/e2e-01-authentication.spec.ts` | `tests/e2e/authentication/e2e-01-authentication.spec.ts` | Moved |
| `tests/e2e/e2e-02-repository-upload.spec.ts` | `tests/e2e/repository_integration/e2e-02-repository-upload.spec.ts` | Moved |
| `tests/e2e/e2e-03-scan-and-findings.spec.ts` | `tests/e2e/static_analysis/e2e-03-scan-and-findings.spec.ts` | Moved |
| `tests/e2e/e2e-04-triage-and-export.spec.ts` | `tests/e2e/outside_scope/e2e-04-triage-and-export.spec.ts` | Moved, tagged `@outside-30-scope` |
| `tests/e2e/e2e-05-version-comparison.spec.ts` | `tests/e2e/repository_integration/e2e-05-version-comparison.spec.ts` | Moved |
| `tests/e2e/e2e-06-rule-configuration.spec.ts` | `tests/e2e/static_analysis/e2e-06-rule-configuration.spec.ts` | Moved |

`docs/test-report.md` (29 November 2026) is a dated report and keeps the paths of that time; use
this table to find a file it names.
