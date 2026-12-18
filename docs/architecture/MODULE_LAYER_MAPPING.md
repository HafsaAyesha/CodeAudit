# Module to layer mapping

Each SRS module (SRS 1.7, M1 to M13) is a feature that spans layers. This file shows where each
module's code lives in each layer. The layer rules themselves are in
[LAYERED_ARCHITECTURE.md](LAYERED_ARCHITECTURE.md). Paths are relative to `backend/app/` and
`frontend/src/`.

The deployed analysers are M8, M9, M11 and M12. M10 is the offline dataset and evaluation
pipeline: it never runs in the API or the worker, and it supplies the exported model that M9
loads.

## Backend

| Module | Presentation | Business | Persistence | Entry point |
| --- | --- | --- | --- | --- |
| M1 Authentication and Profile Management | `routers/auth.py`, `routers/me.py`, `routers/llm_providers.py`, `schemas/auth.py`, `schemas/provider_keys.py`, `dependencies/auth.py`, `dependencies/cookies.py` | `services/authentication/`, `services/profile/` | `repositories/users.py`, `repositories/provider_keys.py`, `security/`, `email/smtp.py`, `llm/` (key checks) | API |
| M2 Project Configuration | `routers/projects.py`, `schemas/projects.py` | `services/projects/projects.py`, `rules/catalogue.py` | `repositories/projects.py` | API |
| M3 Analysis Dashboard | `routers/findings.py` (`/dashboard`) | `services/findings/findings.py` | `repositories/findings.py`, `repositories/scans.py` | API |
| M4 LLM-Assisted Fix and Validation | `routers/ai.py`, `schemas/ai.py` | `services/fixes/`, `workflows/fix_generation.py`, `workflows/fix_validation.py` | `llm/`, `repositories/fixes.py`, `repositories/validations.py`, `repositories/deliveries.py`, `github/client.py`, `redis/jobs.py` | API and `workers/tasks/fixes.py` |
| M5 Repository Parser and Indexer ([data model](../module5-repository-index.md)) | - | `services/analysis/index.py`, `services/analysis/saved_index.py`, `services/analysis/exclusions.py` | `filesystem/workspace.py`, `storage/file_store.py` and `storage/index_store.py` (saved index blobs), `repositories/projects.py` (`index_*` columns) | Worker |
| M6 Repository Integration | `routers/github.py`, `routers/local_repositories.py`, `routers/uploads.py`, `schemas/github.py`, `schemas/local_repositories.py` | `services/repositories/`, `services/analysis/snapshot.py` (snapshot only; no target selection), `workflows/maintenance.py` (start-up sweep of stale workspaces); serves M7 the open Pull Requests through `github_connections.open_pull_requests`; builds the diff-aware change set in `services/repositories/changes.py` (FR10.5) | `github/client.py`, `repositories/github_connections.py`, `repositories/local_repositories.py`, `storage/file_store.py`, `filesystem/archives.py` | API and worker |
| M7 Scan Orchestrator and Job Manager | `routers/scans.py`, `schemas/scans.py` | `services/scans/scans.py`, `services/scans/targets.py` (exclusions and FR12.3 limits), `workflows/scan.py`, `rules/registry.py` | `redis/jobs.py`, `repositories/scans.py` | API and `workers/tasks/scans.py` |
| M8 Static Analysis Engine | - | `services/analysis/analysers/static.py`, `analysers/_ast_checks.py` | `static_tools/runner.py` (Bandit, detect-secrets, Pylint, mypy) | Worker |
| M9 ML Defect Classifier | - | `services/analysis/analysers/ml.py`, `services/analysis/ml_model.py`, `services/analysis/ml_preprocess.py` | `ml/model.py`, `ml/manifest.py` | Worker |
| M10 AI-Defect Dataset and Evaluation Pipeline | - | `services/evaluation/`, `entities/evaluation.py` | `ml/training.py`, `filesystem/datasets.py` | `backend/pipeline/` (offline) |
| M11 Architecture Conformance Checker | `schemas/projects.py` (layer settings) | `services/analysis/analysers/architecture.py` | - (pure computation with networkx) | Worker |
| M12 SE Standards Checker | `schemas/projects.py` (thresholds) | `services/analysis/analysers/se_standards.py` | `static_tools/libraries.py` (Radon, pycodestyle, Vulture) | Worker |
| M13 Results Aggregator and Report Generator | `routers/findings.py`, `schemas/findings.py` | `services/analysis/aggregator.py`, `services/analysis/pr_comments.py`, `services/findings/findings.py`, `services/reports/exports.py` | `repositories/findings.py`, `repositories/scans.py`, `github/client.py` | API and worker |

Shared by every module: `business/entities/`, `business/enums/`, `business/exceptions/`,
`business/transactions.py`, `persistence/database/`, `persistence/mappings/`,
`persistence/repositories/base.py`, `core/config.py`.

## Frontend

| Module | Presentation | Business | Persistence |
| --- | --- | --- | --- |
| M1 | `pages/auth/*`, `pages/settings/ProfileTab.tsx`, `pages/settings/AIProvidersTab.tsx`, `navigation/RequireAuth.tsx` | `services/auth.ts`, `services/ai.ts` (providers), `state/auth.ts`, `state/AuthProvider.tsx`, `state/theme.ts`, `services/preferences.ts` | `endpoints/auth.ts`, `endpoints/ai.ts`, `storage/preferences.ts` |
| M2 | `pages/projects/*`, `pages/project/ProjectSettingsPage.tsx`, `pages/project/settings/*` | `services/projects.ts`, `hooks/project.ts`, `hooks/useTabSave.ts` | `endpoints/projects.ts` |
| M3 | `pages/project/DashboardPage.tsx` | `services/findings.ts` | `endpoints/findings.ts` |
| M4 | `pages/project/fixes/*`, `components/RequestFixDialog.tsx` | `services/ai.ts`, `rules/diff.ts`, `rules/fixes.ts` | `endpoints/ai.ts` |
| M6 | `pages/settings/GitHubTab.tsx`, `pages/settings/LocalReposTab.tsx` | `services/repositories.ts` | `endpoints/repositories.ts` |
| M7 | `pages/project/scans/*`, `components/StartScanDialog.tsx` | `services/scans.ts`, `rules/scans.ts` | `endpoints/scans.ts` |
| M13 | `pages/project/findings/*` | `services/findings.ts` | `endpoints/findings.ts` |

M5, M8, M9, M10, M11 and M12 have no screens of their own; their results reach the user through
M3, M7 and M13.

## Database tables (SDS 3.5) against the migrated schema

Checked on 2026-12-09 by running every migration on an empty PostgreSQL database and comparing
`information_schema.columns` with the column lists in SDS 3.5.1 to 3.5.22. All 22 SDS tables
exist.

| Table | Result |
| --- | --- |
| users, sessions, local_repositories, repository_versions, projects, project_configurations, architecture_layers, layer_dependencies, analyser_runs, scan_analyser_coverage, scan_findings, llm_requests, validation_fixes | Columns match the SDS |
| password_reset_tokens | Adds `created_at` |
| github_connections | Adds `repository_count` (shown on MK3.2) |
| provider_keys | Adds `status_reason` (why a key was marked invalid) |
| scans | Adds `source_context` (keeps findings of branches and Pull Requests apart) |
| findings | Adds `last_scan_id` |
| fix_suggestions | Adds `project_id`, `edit`, `generation`, `failure_kind`, `updated_at` |
| validations | Adds `started_at` |
| deliveries | Adds `patch` (the generated patch file) |
| pr_comments | `github_comment_id` (inline review comment) and `github_review_id` (finding listed in the review body), both nullable, exactly one set (`ck_pr_comments_one_github_id`), as in the SDS 3.5.17 update of 2026-12-09. Adds `project_id`; unique on (project, PR, finding) |
| stored_files | Not in the SDS: holds uploaded archives when no private file store is configured (open item in `CODEAUDIT_CONTEXT.md`) |

`project_configurations` keeps the thresholds in one JSONB column, as SDS 3.5.9 specifies.

## Recorded deviations from the SRS

| Requirement | Implementation | Decision |
| --- | --- | --- |
| SI-5: Tree-sitter data-flow preprocessing for GraphCodeBERT | `ml_preprocess.py` builds the same data-flow edges with Python's `ast` and `tokenize` | Kept by the owner on 2026-12-09; see `docs/ml-classifier.md` |
