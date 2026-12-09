# CodeAudit layered architecture

**Every coding agent and developer must read this document before implementing a feature or
changing existing code.**

> CodeAudit MUST follow strict four-layer architecture. No alternative architectural pattern or hybrid architecture may be introduced. Every new file, class, service, workflow and integration must belong to one of the approved layers. All dependencies must follow the approved downward layer hierarchy. Any architectural deviation requires explicit approval.

This document describes the code as it is on the `strict-four-layers` branch (approved
8 Dec 2026). The audit that led to it is in [LAYERED_AUDIT.md](LAYERED_AUDIT.md). The rules
below are enforced by tests (section 14), so the build fails when code breaks them.

## 1. Strict four-layer architecture

CodeAudit has four horizontal layers. Each layer uses only the layer directly below it.

```
PRESENTATION        backend: app/presentation     frontend: src/presentation
      |
      v
BUSINESS LOGIC      backend: app/business         frontend: src/business
      |
      v
PERSISTENCE         backend: app/persistence      frontend: src/persistence
      |
      v
DATABASE            PostgreSQL tables, constraints and Alembic migrations
                    (the frontend's "database" is the backend API)
```

There is no Clean, Hexagonal or Onion architecture, no ports and adapters, no microservices,
no vertical slices and no extra infrastructure layer. Three kinds of entry points sit outside
the stack and only start work in it:

- `app/main.py` creates the FastAPI app, wires the request unit of work and runs migrations on
  start. It is the backend's startup code.
- `app/workers/` holds the Celery worker. Its tasks call business workflows.
- `backend/pipeline/` holds the Module 10 command-line scripts. They call business workflows.

`app/core/config.py` holds settings that every layer may read.

## 2. Responsibilities of every layer

| Layer | Owns | Never does |
| --- | --- | --- |
| Presentation | FastAPI routers, request and response schemas, request dependencies (session cookie, unit of work), HTTP middleware, mapping `BusinessError` to HTTP status codes. In the frontend: pages, components, layouts, navigation, display formatting. | Business rules, queries, transactions, calls to GitHub, LLM providers, SMTP, Redis or the filesystem. Frontend: axios or `localStorage`. |
| Business logic | Business services and workflows for all 13 modules, entities, enums, rules, business errors, validation, ownership checks, the transaction boundary (`uow.commit()`), scan, fix and validation workflows, AST analysis and indexing algorithms. In the frontend: services, hooks, state, rules, entities. | FastAPI or HTTP objects, SQLAlchemy models or sessions, SQL, Redis, provider SDKs, subprocesses, direct file I/O. |
| Persistence | Repositories, ORM models, the session and unit of work, mapping rows to entities, migrations, the Celery job dispatcher, GitHub, LLM and SMTP clients, filesystem, ZIP and archive storage, static tool execution, model loading and PyTorch. In the frontend: the axios client, endpoint modules, browser storage, API configuration. | Business decisions or whole workflows; importing routers or business services. |
| Database | PostgreSQL tables, foreign keys, CHECK constraints, indexes, the Alembic revisions that create them. | Application logic: no stored procedures or triggers. |

## 3. Final directory structure

### Backend (`backend/`)

```
app/
  main.py                      startup: app factory, middleware, routers, request unit of work
  core/config.py               settings from the environment
  presentation/
    api/routers/               one router per area (paths unchanged, no /v1 prefix, R6)
    api/schemas/               request and response bodies
    dependencies/              auth (session cookie), cookies, database (get_uow)
    middleware/                CORS
    exception_handlers/        BusinessError and validation errors to HTTP responses
  business/
    entities/                  dataclasses for every table, plus the dataset Sample (M10)
    enums/                     allowed values (statuses, providers, stages)
    exceptions/                BusinessError, ErrorKind, DuplicateRecord
    rules/                     rule catalogue (24 static rules and the rest), analyser registry
    transactions.py            the UnitOfWork type services receive; new_unit_of_work for tasks
    services/
      authentication/          registration, login, sessions, password reset (M1)
      profile/                 profile, settings, provider keys, account deletion (M1)
      repositories/            GitHub connection, local repositories, uploads (M1, M6)
      projects/                projects and configuration (M2)
      scans/                   starting and listing scans, diff targets (M7)
      analysis/                index (M5), snapshot (M6), analysers (M8, M9, M11, M12),
                               aggregator and PR comments (M13), ML manifest and predictor (M9)
      findings/                dashboard, findings, status changes (M3, M13)
      fixes/                   fix requests, validation, delivery, prompt, apply (M4)
      reports/                 CSV and JSON exports (M13)
      evaluation/              dataset building, metrics, training, evaluation (M10)
      system/                  readiness check
    workflows/                 scan.py (M7), fix_generation.py and fix_validation.py (M4)
  persistence/
    database/
      models/                  SQLAlchemy tables (SDS 3.5)
      migrations/              Alembic environment and revisions
      session.py               engine and session factory
      unit_of_work.py          UnitOfWork: commit, rollback, unique-violation translation
      migrate.py               upgrade under an advisory lock
    repositories/              one module per area; take a UnitOfWork, return entities
    mappings/                  ORM row <-> entity conversion
    redis/jobs.py              Celery app configuration and dispatch(task_name, ...)
    github/client.py           GitHub App and REST calls
    llm/                       Gemini, OpenAI and Anthropic clients
    email/smtp.py              SMTP
    filesystem/                workspaces, ZIP checks and extraction, dataset files (M10)
    storage/file_store.py      archive storage (database or local disk)
    static_tools/              Bandit, Pylint, mypy, detect-secrets processes; Radon,
                               pycodestyle and Vulture as libraries
    ml/                        manifest file reading, GraphCodeBERT runtime, training loop
    security/                  Argon2 hashing, Fernet encryption
  workers/
    celery_app.py              worker entry point: celery -A app.workers.celery_app worker
    tasks/                     scans.py, fixes.py, system.py: hand over to business workflows
pipeline/                      Module 10 command-line scripts and labels.json
tests/
  unit/                        no database
  integration/                 API and services against PostgreSQL
  architecture/                layer rules (section 14)
  e2e/                         Module 1 workflows end to end
```

### Frontend (`frontend/src/`)

```
app/
  bootstrap/main.tsx           React entry point (index.html loads it)
  providers/                   AppProviders (theme, router, auth), ThemeProvider
  routes/AppRoutes.tsx         route table
presentation/
  pages/                       one component per screen or tab (mockup ids in comments)
  components/                  shared UI, display formatting (format.ts, scanLabels.ts),
                               file download
  layouts/                     app, auth and project shells
  navigation/                  RequireAuth and GuestOnly route guards
business/
  entities/                    API data types
  services/                    the only API surface pages use (authService, projectsService, ...)
  hooks/                       useSubmit, useTabSave, project context
  state/                       auth and theme state (AuthProvider, contexts)
  rules/                       fix overlap, scan activity, side-by-side diff rows
persistence/
  api/clients/http.ts          the axios instance, error reading, session-expired signal
  api/endpoints/               one module per backend area
  storage/preferences.ts       localStorage (theme)
  configuration/api.ts         API base URL
styles/index.css
```

Folders in the approved template that have no code yet are not created empty: backend
`core/logging.py` and `core/bootstrap.py` (startup is `main.py`; logging uses the platform
defaults), frontend `business/workflows`, `persistence/api/mappers` (the API already returns
the entity shapes) and `assets`. Create them when the first file that belongs there is written.

## 4. Dependency hierarchy

Backend imports allowed (a layer may always import itself):

| Code in | May import |
| --- | --- |
| `app/presentation` | business, core |
| `app/business` | persistence, core |
| `app/persistence` | core, and from business only `entities`, `enums` and `exceptions` |
| `app/workers` | business, core, `persistence.redis` (the Celery app and task names) |
| `app/main.py` | presentation, persistence (to wire the unit of work and migrations), core |
| `app/core` | nothing else in `app` |
| `pipeline/` | business, core |

The persistence exception is the data-mapper rule: repositories build and return business
entities and raise `DuplicateRecord`, so they need those three packages and nothing else from
business.

Business code names the unit of work only through `app.business.transactions`, which is the
one business module that imports `app.persistence.database`.

Frontend imports allowed:

| Code in | May import |
| --- | --- |
| `presentation` | presentation, business, styles |
| `business` | business, persistence |
| `persistence` | persistence, and `business/entities` only |
| `app` | everything |

## 5. Forbidden dependencies

1. Presentation importing SQLAlchemy models, sessions or any persistence module.
2. Presentation executing SQL or calling GitHub, LLM, SMTP or Redis clients.
3. Presentation implementing scan orchestration or any business rule.
4. Business importing FastAPI, Starlette or HTTP request and response objects.
5. Business importing ORM models (`app.persistence.database.models`) or sessions.
6. Business executing SQL, opening sessions, accessing Redis or Celery.
7. Business importing provider SDKs (`httpx`, `openai`, `anthropic`, `google`), `subprocess`,
   `tempfile`, `shutil`, `zipfile`, `os`, `torch`, `transformers` or the analysis tool packages.
8. Persistence implementing workflows or importing business services, workflows or rules.
9. Persistence importing routers or anything in presentation.
10. Database revisions importing application code.
11. Workers holding workflow logic instead of calling a business workflow.
12. Frontend presentation importing axios or anything in `persistence`.
13. Frontend code outside `persistence/storage` using `localStorage` or `sessionStorage`.
14. Any of the above done through function-local imports, `importlib`, `__import__`,
    dynamic `import()` or global registries.

## 6. File placement rules

- **New HTTP endpoint:** router function in `presentation/api/routers/<area>.py`, bodies in
  `presentation/api/schemas/<area>.py`. The router calls one business function and shapes the
  result. No class deriving from `BaseModel` in a router file.
- **New business operation:** `business/services/<area>/<file>.py`. It takes a `UnitOfWork`
  first, works on entities, raises `BusinessError(ErrorKind.X, code, message)`, and commits.
- **Long-running work:** a workflow in `business/workflows/`, a task in `workers/tasks/` that
  only opens a unit of work and calls it, and a task name in `persistence/redis/jobs.py`. The
  business service dispatches with `jobs.dispatch(NAME, ...)`.
- **New query:** a function in `persistence/repositories/<area>.py` that takes the unit of work
  and returns entities (`to_entity`, `to_entities`, `maybe`). Repositories never commit.
- **New table or column:** model in `persistence/database/models/`, entity field in
  `business/entities/`, Alembic revision in `persistence/database/migrations/versions/`.
- **New external system, file or process access:** a module in the matching `persistence/`
  folder. Business calls it; it returns plain data.
- **Frontend data:** type in `business/entities/`, call in `persistence/api/endpoints/`,
  re-exported or wrapped in `business/services/`; pages import the service.
- **Frontend logic that isn't display:** `business/rules/`, `business/hooks/` or
  `business/state/`. Display labels, CSS classes and formatting stay in presentation.

## 7. All 13 module mappings

| Module | Presentation | Business | Persistence |
| --- | --- | --- | --- |
| M1 Authentication and Profile | routers `auth`, `me`, `llm_providers`, `github`, `local_repositories`, `uploads`; `dependencies/auth.py`, `cookies.py`; pages `auth/*`, `settings/*` | `authentication/auth.py`, `sessions.py`; `profile/profile.py`, `accounts.py`, `provider_keys.py`; `repositories/github_connections.py`, `local_repositories.py`, `uploads.py` | repositories `users`, `provider_keys`, `github_connections`, `local_repositories`; `security/`, `email/smtp.py`, `github/client.py`, `filesystem/archives.py`, `storage/file_store.py` |
| M2 Project Configuration | router `projects`; schemas `projects`; pages `projects/*`, `project/settings/*` | `projects/projects.py` | repository `projects` |
| M3 Analysis Dashboard | router `findings` (dashboard); `DashboardPage`, `FindingsPage`, `ScansPage` | `findings/findings.py` (dashboard, statistics, filters) | repositories `findings`, `scans` |
| M4 LLM Fix and Validation | router `ai`; schemas `ai`; pages `project/fixes/*` | `fixes/fixes.py`, `validations.py`, `deliveries.py`, `context.py`, `prompt.py`, `apply.py`; workflows `fix_generation.py`, `fix_validation.py` | repositories `fixes`, `validations`, `deliveries`; `llm/`, `github/client.py`, `filesystem/` |
| M5 Parser and Indexer | none (internal) | `analysis/index.py`, `analysis/exclusions.py` (pure AST parsing and indexing) | `filesystem/workspace.py` (source reading) |
| M6 Repository Integration | router `github`, `local_repositories` | `analysis/snapshot.py`, `analysis/pr_comments.py`, `repositories/*` | `github/client.py`, `filesystem/archives.py`, `filesystem/workspace.py`, `storage/file_store.py` |
| M7 Scan Orchestrator | router `scans`; schemas `scans`; `CurrentScanTab`, `ScanHistoryTab`, `StartScanDialog` | `scans/scans.py`; workflow `scan.py` | repository `scans`; `redis/jobs.py`; worker `tasks/scans.py` calls the workflow |
| M8 Static Analysis | none | `analysis/analysers/static.py`, `_ast_checks.py`; the 24 rules in `rules/catalogue.py` | `static_tools/runner.py` (Bandit, Pylint, mypy, detect-secrets processes) |
| M9 ML Defect Classifier | none | `analysis/analysers/ml.py`, `analysis/ml_model.py` (manifest rules, predictor, thresholds), `analysis/ml_preprocess.py` | `ml/manifest.py` (file), `ml/model.py` (PyTorch and Hugging Face) |
| M10 Dataset and Evaluation | `backend/pipeline/` command-line scripts (offline, never run by the API or worker) | `evaluation/dataset.py`, `metrics.py`, `training.py`, `evaluation.py`, `samples.py` | `filesystem/datasets.py`, `ml/training.py`, `ml/model.py` |
| M11 Architecture Checker | Project Settings Architecture tab | `analysis/analysers/architecture.py` (rules, violation detection, networkx graphs) | `filesystem/workspace.py` via the index |
| M12 SE Standards Checker | none | `analysis/analysers/se_standards.py` (thresholds and decisions) | `static_tools/libraries.py` (Radon, pycodestyle, Vulture) |
| M13 Results Aggregator and Reports | router `findings` (exports, status) | `analysis/aggregator.py`, `reports/exports.py`, `findings/findings.py` | repositories `findings`, `scans` |

## 8. Frontend layering

- Pages and components get data only through `business/services/*` and state through
  `business/state/*`. They never import axios or `persistence/*`.
- `business/services/*` expose the endpoint objects under service names (`projectsService`,
  `fixesService`, ...). Where the frontend has no logic of its own, a service is a direct
  re-export, so tests that mock an endpoint module also cover the service.
- `persistence/api/clients/http.ts` is the only axios instance. It turns a 401 into the
  "session expired" signal, which `business/state/AuthProvider` subscribes to through
  `onSessionExpired`.
- Theme choice is stored by `persistence/storage/preferences.ts`; `app/providers/ThemeProvider`
  applies it to the document.
- The frontend has no database. It does not repeat backend business rules; its rules are
  display-side checks such as "two selected fixes overlap".

## 9. Backend layering

- **Unit of work.** Each request gets a `UnitOfWork` from `presentation/dependencies/database.py`
  (configured in `main.py` with `persistence.database.unit_of_work.open_unit_of_work`). Worker
  tasks open one with `business.transactions.new_unit_of_work()`. Business services commit or
  roll back through it; repositories never commit. A unique-constraint violation surfaces as
  `DuplicateRecord`.
- **Entities.** Business code works on dataclasses from `business/entities/`. A repository
  `save()` writes an entity's fields back to its row; `add()` inserts and copies generated ids
  and defaults back.
- **Errors.** Business raises `BusinessError(kind, code, message, fields=None, **extra)`.
  `presentation/exception_handlers` maps the kind to a status: `BAD_REQUEST` 400,
  `UNAUTHENTICATED` 401, `NOT_FOUND` 404, `CONFLICT` 409, `GONE` 410, `INVALID` 422, `LOCKED` 423,
  `UPSTREAM_ERROR` 502, `UNAVAILABLE` 503, `UPSTREAM_TIMEOUT` 504. The JSON body is unchanged:
  `{"detail": {"code", "message", "fields"?}}`.
- **API contract.** Paths, parameters, request bodies and responses are unchanged: the OpenAPI
  document generated from this code is identical to the one from `main` before the refactor.

## 10. Database and persistence separation

- SQLAlchemy models, sessions and queries exist only in `app/persistence`.
- The schema is the approved SDS schema. The refactor moved the Alembic folder to
  `app/persistence/database/migrations` (`alembic.ini` points there) and changed no revision;
  `alembic check` reports no differences between the models and the migrations.
- Revision scripts import only Alembic and SQLAlchemy. No stored procedures or triggers.
- Every user-owned table still cascades from `users` (R7 in `CODEAUDIT_CONTEXT.md`).

## 11. Background processing rules

```
Router -> business service -> persistence/redis/jobs.dispatch -> Celery / Redis
       -> workers/tasks/<task> -> business workflow -> persistence
```

- Task names are constants in `persistence/redis/jobs.py`: `codeaudit.run_scan`,
  `codeaudit.generate_fixes`, `codeaudit.validate_fixes` (and `codeaudit.ping`).
- A task opens a unit of work, calls the workflow and, on Celery's soft time limit, calls the
  workflow's `fail()` with its time-out message. It contains no other logic.
- Business services keep an `_enqueue` test seam; tests replace it to run the workflow inline.
- The worker starts with `celery -A app.workers.celery_app worker`.

## 12. External integration rules

All external systems are reached only from `app/persistence`:

| System | Module |
| --- | --- |
| GitHub REST and App | `persistence/github/client.py` |
| Gemini, OpenAI, Anthropic | `persistence/llm/` |
| SMTP | `persistence/email/smtp.py` |
| Redis and Celery | `persistence/redis/jobs.py` |
| Filesystem, temporary workspaces, ZIP | `persistence/filesystem/`, `persistence/storage/` |
| Bandit, Pylint, mypy, detect-secrets (processes); Radon, pycodestyle, Vulture (libraries) | `persistence/static_tools/` |
| PyTorch and Hugging Face | `persistence/ml/` |

Business turns their errors into `BusinessError` (for example
`business/services/repositories/github_connections.api_error`). A provider change touches only
its persistence module.

## 13. Testing requirements

- Backend: `cd backend && uv run ruff check . && uv run ruff format --check . && uv run pytest`.
  Tests live in `tests/unit` (no database), `tests/integration` (PostgreSQL),
  `tests/architecture` and `tests/e2e`.
- Frontend: `cd frontend && npm run lint && npm run build && npm test`. Component tests sit
  next to the code; `tests/architecture/layers.test.ts` checks the layers.
- A new business operation gets an integration test through its API route or service. A new
  layer rule gets a check in the architecture tests and a planted violation in their self-test.

## 14. Architecture enforcement

| Test | What it checks |
| --- | --- |
| `backend/tests/architecture/test_layers.py::test_every_module_follows_the_layer_rules` | Parses every module in `app/` and `pipeline/` (not imports them) and checks every import, including ones inside functions, against section 4 and the forbidden libraries of section 5; ORM models and sessions only in persistence; business reaches `persistence.database` only through `business/transactions.py` |
| `...::test_persistence_takes_only_entities_enums_and_errors_from_business` | The data-mapper exception stays narrow |
| `...::test_no_dynamic_imports_outside_persistence` | No `importlib.import_module` or `__import__` |
| `...::test_migrations_hold_schema_only` | Database revisions import Alembic and SQLAlchemy only |
| `...::test_worker_tasks_only_hand_over_to_business_workflows` | Every Celery task calls a business workflow and stays small |
| `...::test_routers_contain_no_request_models` | Bodies live in `api/schemas` |
| `...::test_approved_folders_exist` | The section 3 folders exist |
| `...::test_the_checker_catches_violations` | Planted violations are reported, so the checker can't pass silently |
| `frontend/tests/architecture/layers.test.ts` | Frontend imports follow section 4; only `persistence/api` imports axios; presentation never imports persistence; storage only in `persistence/storage`; no dynamic `import()`; a planted-violation self-test |

CI (`.github/workflows/ci.yml`) runs both as named "Layered architecture rules" steps before
the full suites.

## 15. Future coding instructions

1. Read this document and `CODEAUDIT_CONTEXT.md` before changing code.
2. Decide the layer of every new file first, using section 6. If a file seems to need two
   layers, split it.
3. Never import upward, never bypass a layer, never hide an import inside a function to avoid
   a cycle. Remove the cycle instead.
4. Don't add a pattern, abstraction or folder outside this structure (no ports, adapters,
   interfaces for their own sake, service locators or registries). Plain functions and
   modules are the default.
5. Keep API paths and response shapes stable; check with the OpenAPI document.
6. Run both architecture suites before pushing. Don't weaken or skip a rule to make a change
   pass; a change that needs a new rule or exception needs the owner's explicit approval and
   an update to this document in the same pull request.
7. Keep this document in step with the code: it must describe the structure that exists.
