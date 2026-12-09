# CodeAudit layered architecture audit (Phase 1)

Date: 8 Dec 2026. Base: `main` at `a608d3b`, after PR #27.
Scope: every file in `backend/app` (102 modules, 11,537 lines), `backend/pipeline` (6 files), `backend/tests` (21 files), `frontend/src` (60 source files, 6,816 lines), the configuration files and the documentation.

This report gives the state before the strict four-layer refactor and the plan for that refactor. Once the refactor is done, `LAYERED_ARCHITECTURE.md` records the final structure.

## 1. Existing directory structure

### Backend

| Directory | Files | Classified today as |
| --- | --- | --- |
| `app/api/routes/` (11 routers), `api/deps.py`, `api/cookies.py` | 14 | Presentation |
| `app/schemas/` | 6 | Presentation (request and response bodies). Bodies for projects, scans, findings and ai are still defined inside the routers. |
| `app/services/` | 15 | Business, but they use ORM models, SQL and sessions directly |
| `app/analysis/` (orchestrator, snapshot, index, aggregator, rules, registry, exclusions, tools, pr_comments, `analysers/*`) | 16 | A mix: pure algorithms (business), subprocess and filesystem work (persistence), SQL in `orchestrator`, `aggregator` and `pr_comments` (persistence) |
| `app/fixes/` (context, prompt, edits, apply, generator, validator) | 7 | A mix: workflows (business) with SQL in `generator` and `validator`, and imports of `services` |
| `app/llm/` | 6 | External provider clients (persistence) |
| `app/ml/` | 4 | `preprocess.py` is pure `ast` code (business); `model.py` loads torch (persistence); `manifest.py` reads files (persistence) |
| `app/repositories/` | 8 | Persistence (added in PR #27) |
| `app/integrations/` | 4 | Persistence (GitHub, SMTP, ZIP), added in PR #27 |
| `app/models/` | 7 | Persistence: database models |
| `app/core/` (config, db, errors, security, crypto, migrations) | 7 | Mixed: config (core); `db` and `migrations` (persistence); `security` and `crypto` (persistence: hashing and encryption); `errors` (an HTTP exception used by every layer) |
| `app/worker/` (celery_app, tasks) | 3 | Worker entry points. The tasks call the engines directly, not the services. |
| `alembic/versions/` | 6 | Database layer (migrations) |
| `pipeline/` (M10, offline) | 6 | A mix: metrics (business), dataset file access (persistence), training (persistence ML) |
| `tests/` | 21, flat | No unit, integration or architecture split |

### Frontend

| Directory | Classified today as |
| --- | --- |
| `pages/`, `components/`, `layouts/` | Presentation. 34 of 41 files also import `api/*` directly. |
| `api/` (client plus one module per resource) | Persistence (axios) |
| `auth/` (AuthProvider, RequireAuth, auth) | A mix: session state (business), route guard (presentation) |
| `theme/` | A mix: state (business) and `localStorage` (persistence) |
| `lib/` (format, diff, scans) | A mix: display formatting (presentation), scan rules (business). `lib/scans.ts` imports `api`. |
| `App.tsx`, `main.tsx` | App bootstrap and routes |

## 2. Layer violations against the strict four-layer rules

The counts come from an `ast` import scan of every module. `tests/architecture` replaces this scan once the refactor is done.

### Presentation reaching past Business

| File | Violation |
| --- | --- |
| `api/routes/projects.py` | 24 SQL or session calls (`select`, `db.add`, `db.commit`, `db.execute(delete(...))`). Imports `models`, `analysis` and `integrations.github`. Architecture-layer saving logic lives in the route. |
| `api/routes/scans.py` | 7 SQL calls. Imports `models`, `analysis.registry`, `analysis.rules` and `integrations.github`. |
| `api/routes/findings.py` | SQL on `ScanFinding`. Imports `analysis.rules`. |
| `api/routes/ai.py` | `db.get(Finding, …)` while building responses. |
| `api/routes/health.py` | Runs `SELECT 1` directly. |
| `api/deps.py` | Imports `models.User` and `sqlalchemy.orm.Session`. |
| All 11 routers | Import `app.models` for type hints and `sqlalchemy.orm.Session` for `get_db` (prohibited dependencies 1 and 2). |
| `schemas/github.py` | Imports `models.GitHubConnection`. |
| `schemas/projects.py` | Imports `analysis.rules`. |

### Business using database, HTTP or provider SDK code

| Files | Violation |
| --- | --- |
| All 15 `services/*` | Import ORM models (rule 8). 12 of them build SQL themselves (rule 10). 21 files raise `ApiError`, which is a FastAPI `HTTPException` (rule 7). |
| `services/scans.py`, `fixes.py`, `validations.py` | Import `app.worker.tasks` lazily to enqueue work, which forms a cycle: services → worker → engines → services. |
| `services/projects.py`, `services/deliveries.py` | Use `zipfile` and `tempfile` (filesystem and ZIP work in business). |
| `services/provider_keys.py`, `services/fixes.py` | Import `app.llm` provider classes (rule 12). |
| `analysis/orchestrator.py`, `aggregator.py`, `pr_comments.py`, `snapshot.py` | SQL and sessions inside analysis workflows (rule 10). |
| `fixes/generator.py`, `fixes/validator.py` | SQL, plus imports of `services.fixes` and `services.provider_keys`, in both directions. |
| `analysis/analysers/static.py`, `analysis/tools.py` | `subprocess` tool execution mixed into rule logic. |
| `analysis/analysers/ml.py` | Imports `ml.model` (torch loading). |

### Workers

| File | Violation |
| --- | --- |
| `worker/tasks.py` | Calls `analysis.orchestrator.run_scan`, `fixes.generator.generate` and `fixes.validator.run_validation` directly, and reads `Scan` with `db.get`. It doesn't go through a business service (sections 9 and 16). |

### Core

`core/errors.py` (HTTP), `core/db.py` and `core/migrations.py` (database), and `core/security.py` and `core/crypto.py` (hashing and encryption) all sit in `core`. The target `core` holds configuration and startup only.

## 3. Circular and lazy imports

Ten modules use function-local imports to avoid cycles:

- **Enqueueing work:** `services/fixes.py` → `worker.tasks`, `services/validations.py` → `worker.tasks`, `services/scans.py` → `worker.tasks`. The cycle is worker.tasks → engines → services.
- **Service-to-service:** `services/fixes.py` → `services.validations` and `services.findings`; `services/accounts.py` → `services.scans` and `services.validations`; `services/projects.py` → `models`, `services.scans` and `services.validations`; `services/local_repositories.py` → `services.fixes`.
- **Analysis registry:** `analysis/registry.py` → `analysis.rules` and `analysis.analysers`. This registers the analysers by import side effect.
- **Worker:** `worker/tasks.py` imports the engines lazily.

## 4. Duplicated or misplaced business logic

- **Project name uniqueness:** checked in `api/routes/projects.py` (`_name_taken`) rather than in a service.
- **Building project responses:** `project_out` and `settings_out` in the routes run queries (local repository, last scan, layer dependencies).
- **Saving architecture layers:** the delete and re-insert, and the dependency graph checks, happen in the route.
- **Failing a scan on timeout:** `worker/tasks.py` reimplements this by calling the orchestrator's private `_fail`.
- **Active-work checks:** `active_scan` and `active_validation` are reached from three services through lazy imports.

## 5. External integration coupling

| Integration | Used from (today) |
| --- | --- |
| GitHub REST (httpx, jwt) | `integrations/github.py`. Called from services, analysis (`snapshot`, `orchestrator`, `pr_comments`) and routes (`projects`, `scans`). |
| LLM providers (httpx, anthropic) | `llm/*`. Called from `fixes/generator.py`, `services/provider_keys.py` and `services/fixes.py`. |
| SMTP | `integrations/email.py`, called from `services/auth.py` |
| Celery / Redis | `worker/*`, imported lazily from services |
| Filesystem, ZIP, tempfile | `integrations/archives.py`, `repositories/storage.py`, `analysis/snapshot.py`, `analysis/tools.py`, `services/projects.py`, `services/deliveries.py`, `services/local_repositories.py`, `services/uploads.py` |
| Static tools (bandit, pylint, mypy, pycodestyle, radon, vulture, detect-secrets) | `analysis/tools.py`, `analysis/analysers/static.py`, `analysis/analysers/se_standards.py` |
| PyTorch and Transformers | `ml/model.py` |

## 6. Frontend coupling

- 34 presentation files (pages, components and layouts) import `api/*` directly (prohibited dependency 16). The only files that don't are `Alert`, `ConfirmButton`, `Field`, `AuthLayout`, `NotFoundPage`, `SettingsPage` and `ScansPage`.
- `components/useForm.ts`, `lib/scans.ts`, `pages/projects/project.ts` and `pages/project/settings/useTabSave.ts` are logic files that also import `api`.
- `theme/ThemeContext.tsx` accesses `localStorage` directly.

## 7. Target structure and dependency rules

```
backend/app/
  presentation/
    api/routers/          HTTP routers (paths unchanged; no /v1 prefix, R6)
    api/schemas/          request and response bodies
    dependencies/         auth and unit-of-work dependencies, cookies
    exception_handlers/   BusinessError → HTTP status and JSON
  business/
    entities/             plain dataclasses returned by persistence
    enums/                statuses, providers, themes
    exceptions/           BusinessError with error kinds (no HTTP status codes)
    rules/                rule catalogue, analyser registry
    services/<area>/      authentication, profile, repositories, projects, scans,
                          analysis, findings, fixes, reports, evaluation
    workflows/            scan, fix generation, fix validation, delivery
  persistence/
    database/             models/, session.py, unit_of_work.py, migrate.py,
                          migrations/ (Alembic, moved from backend/alembic)
    repositories/         all SQL, one module per area; returns entities
    mappings/             ORM row → entity
    github/  llm/  email/  redis/ (job dispatch)  filesystem/ (ZIP, workspaces)
    static_tools/  ml/  storage/  security/ (password hashing, encryption)
  workers/                celery_app.py, tasks/ (each task calls a business workflow)
  core/                   config.py only
  main.py                 builds the app and wires the layers together
```

Allowed imports (enforced by `tests/architecture`):

| Layer | May import |
| --- | --- |
| presentation | presentation, business, core |
| business | business, persistence (except `persistence.database.models` and `sqlalchemy`), core |
| persistence | persistence, `business.entities`, `business.enums`, `business.exceptions`, core |
| workers | workers, business, `persistence.database.unit_of_work`, core |
| core | core |
| main | everything (startup wiring only) |

**Why persistence may import `business.entities`.** This is the data mapper approach. Persistence turns database rows into the business layer's plain data entities, so the business layer never sees an ORM object. Entities and enums contain no logic, so persistence still doesn't call upward into business behaviour. The rule is narrow: persistence may not import business services, workflows or rules.

## 8. File migration mapping (backend)

| From | To |
| --- | --- |
| `api/routes/*.py` | `presentation/api/routers/*.py` |
| `schemas/*.py` and the bodies inside routers | `presentation/api/schemas/*.py` |
| `api/deps.py`, `api/cookies.py` | `presentation/dependencies/` |
| `core/errors.py` and the handler in `main.py` | `business/exceptions/` and `presentation/exception_handlers/` |
| `services/auth.py`, `sessions.py` | `business/services/authentication/` |
| `services/profile.py`, `accounts.py` | `business/services/profile/` |
| `services/github_connections.py`, `local_repositories.py`, `uploads.py` | `business/services/repositories/` |
| `services/projects.py`, the project logic in `routes/projects.py` | `business/services/projects/` |
| `services/scans.py` | `business/services/scans/` |
| `analysis/index.py`, `base.py`, `exclusions.py`, `analysers/*`, `aggregator.py` (matching logic), `pr_comments.py` (formatting) | `business/services/analysis/` |
| `analysis/rules.py`, `registry.py` | `business/rules/` |
| `analysis/orchestrator.py`, `analysis/snapshot.py` (coordination) | `business/workflows/scan.py` |
| `services/findings.py` | `business/services/findings/` |
| `services/exports.py` | `business/services/reports/` |
| `services/fixes.py`, `validations.py`, `deliveries.py`, `provider_keys.py`, `fixes/context.py`, `prompt.py`, `edits.py`, `apply.py` | `business/services/fixes/` |
| `fixes/generator.py`, `fixes/validator.py` | `business/workflows/fix_generation.py`, `fix_validation.py` |
| `ml/preprocess.py` | `business/services/analysis/ml_preprocess.py` |
| `pipeline/metrics.py` | `business/services/evaluation/metrics.py`. The pipeline scripts stay as offline entry points. |
| `models/*` | `persistence/database/models/*` |
| `core/db.py`, `core/migrations.py` | `persistence/database/session.py`, `migrate.py` |
| `alembic/` | `persistence/database/migrations/` |
| `repositories/*` and all SQL in services, routes and engines | `persistence/repositories/*` |
| `integrations/github.py` | `persistence/github/client.py` |
| `integrations/email.py` | `persistence/email/smtp.py` |
| `integrations/archives.py`, temporary workspaces | `persistence/filesystem/` |
| `repositories/storage.py` | `persistence/storage/` |
| `llm/*` | `persistence/llm/*` |
| `analysis/tools.py` and the tool invocations | `persistence/static_tools/` |
| `ml/model.py`, `ml/manifest.py` | `persistence/ml/` |
| `core/security.py`, `core/crypto.py` | `persistence/security/` |
| The lazy `worker.tasks` imports in services | `persistence/redis/jobs.py` (Celery `send_task` by name) |
| `worker/*` | `workers/celery_app.py`, `workers/tasks/*` |
| `tests/*.py` | `tests/unit/`, `tests/integration/`, `tests/architecture/`, `tests/e2e/` |

## 9. File migration mapping (frontend)

| From | To |
| --- | --- |
| `pages/*`, `components/*` (UI), `layouts/*` | `presentation/pages`, `presentation/components`, `presentation/layouts` |
| `auth/RequireAuth.tsx` | `presentation/navigation/` |
| `api/client.ts` | `persistence/api/clients/` |
| `api/{auth,projects,scans,findings,ai,repositories}.ts` | `persistence/api/endpoints/`. Types move to `business/entities`. |
| New per-area services that pages call | `business/services/*`, one per area |
| `auth/AuthProvider.tsx`, `auth/auth.ts`, `theme/ThemeContext.tsx` | `business/state/`, plus `app/providers/` |
| `localStorage` access | `persistence/storage/` |
| `components/useForm.ts`, `pages/project/settings/useTabSave.ts`, `pages/projects/project.ts` | `business/hooks/` |
| `lib/scans.ts`, `lib/diff.ts` | `business/rules/` |
| `lib/format.ts` | `presentation/formatting/` (display only) |
| `App.tsx`, `main.tsx` | `app/routes/`, `app/bootstrap/` |
| `index.css` | `styles/` |

## 10. Refactoring plan (phases 2 to 12)

1. **Phase 2:** create the directories, then move the files with `git mv` (history kept), rewrite the imports, and keep the tests green after every move.
2. **Phase 3:** routers hold HTTP only. Move all router SQL into business services. Move inline schemas to `api/schemas`. Add the `BusinessError` handler.
3. **Phase 4:** business services take a `UnitOfWork` instead of a `Session` and work with entities. They raise `BusinessError`. The lazy imports are removed.
4. **Phase 5:** repositories hold every query and return entities through `mappings`. All external clients live under `persistence/`.
5. **Phase 6:** move Alembic under `persistence/database/migrations`. Confirm that `alembic check`, the `test_schema` migration-equals-models test and `upgrade head` from empty all still pass.
6. **Phase 7:** frontend layers. Pages call business services, business calls persistence endpoints, and only `persistence/api` imports axios.
7. **Phase 8:** worker tasks call the business workflows, and services enqueue through `persistence/redis/jobs.py`.
8. **Phase 9:** check each of the 13 modules against its section 7 mapping.
9. **Phase 10:** full backend and frontend suites, backend start, Celery worker start.
10. **Phase 11:** `tests/architecture/` (backend imports) and a vitest test for frontend imports, both run by the existing CI.
11. **Phase 12:** `docs/architecture/LAYERED_ARCHITECTURE.md`, `CODEAUDIT_CONTEXT.md` R3 and R5, and the README.

**Unchanged throughout:** API paths and bodies, the database schema and migrations, the rule set (24 static rules), the UI, and the dependencies.
