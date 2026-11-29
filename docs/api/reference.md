# CodeAudit API reference

Generated from the FastAPI application by `backend/scripts/export_api_docs.py`; do not
edit by hand. The live OpenAPI document and an interactive explorer are served at
`/api/openapi.json` and `/api/docs`.

All endpoints are under `/api`. Authentication is a session cookie set by
`POST /api/auth/login`. Errors use one shape:
`{"detail": {"code": ..., "message": ..., "fields": {...}}}`.

## Contents

- [Health](#health)
- [Authentication](#authentication)
- [Profile](#profile)
- [GitHub](#github)
- [Local repositories](#local-repositories)
- [Projects](#projects)
- [Scans](#scans)
- [Findings](#findings)
- [AI fixes and delivery](#ai-fixes-and-delivery)

## Health

### `GET /api/health`

Liveness probe: the API process is up.

Responses: `200` object.

### `GET /api/health/ready`

Readiness probe: the API can reach the database.

Responses: `200` object.


## Authentication

### `POST /api/auth/register`

FR1.1 to FR1.5. The user then logs in (E1.5 redirects to Log In).

Request body (application/json): RegisterIn

- `full_name`: string
- `email`: string
- `password`: string
- `confirm_password`: string

Responses: `201` UserOut.

### `POST /api/auth/login`

FR2.3: never reveal whether the email exists; lock for 15 min after 5 failures.

Request body (application/json): LoginIn

- `email`: string
- `password`: string

Responses: `200` UserOut.

### `POST /api/auth/logout`

FR3.5. Running scans are unaffected: they belong to the worker, not the session.

Responses: `204`.

### `POST /api/auth/forgot-password`

FR2.8: same response whether or not the email is registered.

Request body (application/json): ForgotPasswordIn

- `email`: string

Responses: `202` object.

### `GET /api/auth/reset-password/{token}`

E2.10 / E2.11: tell the reset screen whether to show the form.

Parameters: `token` (path).

Responses: `200` object.

### `POST /api/auth/reset-password`

FR2.9: set the password, end all sessions and clear any login block.

Request body (application/json): ResetPasswordIn

- `token`: string
- `password`: string
- `confirm_password`: string

Responses: `200` object.


## Profile

### `GET /api/me`

Get Me

Responses: `200` UserOut.

### `PUT /api/me`

FR3.2. Changing the email requires the current password.

Request body (application/json): ProfileUpdateIn

- `full_name`: string
- `email`: string
- `current_password` (optional): string or null

Responses: `200` UserOut.

### `POST /api/me/password`

FR3.3. Other sessions are ended so a stolen session cannot outlive the change.

Request body (application/json): PasswordChangeIn

- `current_password`: string
- `new_password`: string
- `confirm_password`: string

Responses: `204`.

### `PUT /api/me/settings`

FR3.4: theme and default findings filters.

Request body (application/json): SettingsIn

- `theme`: string
- `default_findings_filters`: FindingsFilters

Responses: `200` UserOut.

### `GET /api/me/running-jobs`

FR3.6 and E3.8: whether a scan, fix generation, validation or Pull Request creation is running
for the user's projects. Response: `{"running": boolean}`.

Responses: `200`.

### `POST /api/me/delete`

FR3.6: permanent deletion after password confirmation. Refused with `409 work_running` while a
scan, fix generation, validation or Pull Request creation runs (checked before the password).

Request body (application/json): DeleteAccountIn

- `password`: string

Responses: `204`; `400 wrong_password`; `409 work_running`.


## GitHub

Every operation on a GitHub repository (project creation, branch change, folder picker,
Pull Request list, starting a scan, preparing its snapshot in the worker, branch check and fix
Pull Request) first checks that the user's installation still grants the repository. A missing
grant answers `409 repository_not_accessible` and leaves the connection valid.

### `GET /api/github/connection`

Get Connection

Responses: `200` ConnectionOut.

### `DELETE /api/github/connection`

FR3.11: unlink the installation. GitHub projects keep their history but cannot be
scanned until GitHub is authorized again. Uninstalling the App is done on GitHub.

Responses: `204`.

### `POST /api/github/connect`

E3.12: returns the GitHub URL to send the browser to, and sets a CSRF state cookie.

Responses: `200`.

### `GET /api/github/callback`

GitHub redirects here after the App is installed (or authorized).

The installation id in the URL is not trusted on its own: it is linked only if GitHub
confirms, with the user's own OAuth token, that this GitHub user can access it.

Parameters: `state` (query, optional), `code` (query, optional), `installation_id` (query, optional), `setup_action` (query, optional).

Responses: `200`.

### `GET /api/github/repositories`

FR3.12 / FR3.14: always reloaded from GitHub (no webhooks). Each repository carries `project`:
the name of the user's own project for it, or null (MK3.2 "In project").

Responses: `200` RepoListOut.

### `GET /api/github/repositories/{owner}/{repo}/branches`

Branches of a repository the installation grants.

Parameters: `owner` (path), `repo` (path).

Responses: `200` object; `409 repository_not_accessible` when the installation doesn't grant
the repository (public repositories included); `409 github_invalid` when GitHub rejects the
installation (E3.16).


## Local repositories

### `GET /api/local-repositories`

FR3.16: the user's local repositories. Each version carries `scan_numbers`, the scans that used
it (FR3.20 "Used by").

Responses: `200` list of LocalRepositoryOut.

### `POST /api/local-repositories`

E3.20 to E3.22: validate, store and register as v1.

Request body (multipart/form-data): Body_upload_repository_api_local_repositories_post

- `name`: string
- `file` (optional): string or null
- `upload_id` (optional): string or null

Responses: `201` LocalRepositoryOut; `409` `name_taken`; `422`
`archive_rejected` (also for files over 50 MB; parts of a rejected upload are deleted).

### `POST /api/local-repositories/{repo_id}/versions`

E3.23: add the next version and cancel unfinished fix work for the previous one.

Parameters: `repo_id` (path).

Request body (multipart/form-data): Body_upload_version_api_local_repositories__repo_id__versions_post

- `file` (optional): string or null
- `upload_id` (optional): string or null

Responses: `201` LocalRepositoryOut; `422` `archive_rejected`. The previous version's archive
is kept until the new version is committed.

### `DELETE /api/local-repositories/{repo_id}`

FR3.21: blocked while linked to a project (E3.26).

Parameters: `repo_id` (path).

Responses: `204`.

### `POST /api/uploads`

Start Upload

Request body (application/json): UploadIn

- `filename`: string
- `size_bytes`: integer

Responses: `201` UploadOut.

### `PUT /api/uploads/{upload_id}/parts/{number}`

Put Part

Parameters: `upload_id` (path), `number` (path).

Responses: `204`.


## Projects

### `GET /api/analysis/rules`

FR5.7: rules grouped by analyser with ID, name, description and default severity.

Responses: `200` object.

### `GET /api/projects`

List Projects

Responses: `200` list of ProjectOut.

### `POST /api/projects`

FR4.7 to FR4.12.

Request body (application/json): ProjectCreateIn

- `name`: string
- `source_type`: string
- `github_repo_full_name` (optional): string or null
- `branch` (optional): string or null
- `local_repository_id` (optional): integer or null

Responses: `201` ProjectOut.

### `GET /api/projects/{project_id}`

Get Project

Parameters: `project_id` (path).

Responses: `200` ProjectOut.

### `PUT /api/projects/{project_id}`

FR4.5: rename, and for GitHub projects change the branch. The source is fixed.

Parameters: `project_id` (path).

Request body (application/json): ProjectUpdateIn

- `name`: string
- `branch` (optional): string or null

Responses: `200` ProjectOut.

### `DELETE /api/projects/{project_id}`

FR4.6 / E4.10.

Parameters: `project_id` (path).

Responses: `204`.

### `GET /api/projects/{project_id}/folders`

FR5.3: folder structure for the layer path picker.

Parameters: `project_id` (path).

Responses: `200`.

### `GET /api/projects/{project_id}/settings`

Get Settings

Parameters: `project_id` (path).

Responses: `200` SettingsOut.

### `PUT /api/projects/{project_id}/settings/architecture`

FR5.1 to FR5.6: layers, their paths and the allowed import directions.

Parameters: `project_id` (path).

Request body (application/json): ArchitectureIn

- `layers`: list of LayerIn
- `allowed` (optional): list of list of 

Responses: `200`.

### `PUT /api/projects/{project_id}/settings/rules`

FR5.9 to FR5.12. Only non-default settings are stored.

Parameters: `project_id` (path).

Request body (application/json): RulesIn

- `enabled_analysers`: list of string
- `rule_settings`: object

Responses: `200`.

### `PUT /api/projects/{project_id}/settings/thresholds`

FR5.13 to FR5.18.

Parameters: `project_id` (path).

Request body (application/json): ThresholdsIn

- `max_function_lines`: integer
- `max_class_lines`: integer
- `max_module_lines`: integer
- `max_nesting`: integer
- `max_complexity`: integer
- `min_duplicate_lines`: integer
- `docstrings_required`: list of string

Responses: `200`.

### `PUT /api/projects/{project_id}/settings/exclusions`

FR5.19 to FR5.22. PR comments are for GitHub projects only (E5.10).

Parameters: `project_id` (path).

Request body (application/json): ExclusionsIn

- `exclusions`: list of string
- `pr_comments_enabled`: boolean

Responses: `200`.


## Scans

### `GET /api/projects/{project_id}/scan-options`

What the Start Scan dialog may offer (E6.5, E6.9).

Parameters: `project_id` (path).

Responses: `200`.

### `GET /api/projects/{project_id}/scans`

FR7.5 / FR7.6: newest first, filterable by type and status.

Parameters: `project_id` (path), `scan_type` (query, optional), `status` (query, optional).

Responses: `200` list of ScanOut.

### `POST /api/projects/{project_id}/scans`

Start Scan

Parameters: `project_id` (path).

Request body (application/json): StartScanIn

- `scan_type` (optional): string
- `analysers`: list of string
- `diff_mode` (optional): string or null
- `pr_number` (optional): integer or null
- `base` (optional): string or null
- `head` (optional): string or null

Responses: `201` ScanOut.

### `GET /api/projects/{project_id}/scans/current`

E7.6 / E7.7: the running scan, or else the latest one.

Parameters: `project_id` (path).

Responses: `200` ScanOut or null.

### `GET /api/projects/{project_id}/scans/{scan_number}`

Get Scan

Parameters: `project_id` (path), `scan_number` (path).

Responses: `200` ScanOut.

### `GET /api/projects/{project_id}/pull-requests`

FR6.11: open Pull Requests whose base is the project's branch (E6.6).

Parameters: `project_id` (path).

Responses: `200` list of PullRequestOut.


## Findings

### `GET /api/projects/{project_id}/dashboard`

Dashboard

Parameters: `project_id` (path).

Responses: `200`.

### `GET /api/projects/{project_id}/findings`

FR8.1 to FR8.4: one completed scan's findings, filtered and sorted.

Parameters: `project_id` (path), `scan` (query, optional), `severity` (query, optional), `category` (query, optional), `file` (query, optional), `analyser` (query, optional), `status` (query, optional), `sort` (query, optional), `order` (query, optional).

Responses: `200`.

### `GET /api/projects/{project_id}/findings/{finding_id}`

FR8.12 to FR8.14: location, code, evidence per analyser and status history.

Parameters: `project_id` (path), `finding_id` (path), `scan` (query, optional).

Responses: `200`.

### `POST /api/projects/{project_id}/findings/status`

Change Status

Parameters: `project_id` (path).

Request body (application/json): StatusIn

- `finding_ids`: list of string
- `status`: string

Responses: `200`.

### `GET /api/projects/{project_id}/exports`

FR8.9 to FR8.11: a downloadable CSV or JSON file.

Parameters: `project_id` (path), `content` (query), `format` (query), `scan` (query, optional), `severity` (query, optional), `category` (query, optional), `file` (query, optional), `analyser` (query, optional), `status` (query, optional), `sort` (query, optional), `order` (query, optional).

Responses: `200`.


## AI fixes and delivery

### `GET /api/me/llm-providers`

List Providers

Responses: `200`.

### `PUT /api/me/llm-providers/default`

Set Default

Request body (application/json): DefaultIn

- `provider`: string

Responses: `200`.

### `PUT /api/me/llm-providers/{provider}`

Save Key (FR3.23, E3.28 to E3.30). The key is checked with a minimal provider request first
and saved, encrypted, only if the check succeeds. A failed check leaves any saved key as it was.

Parameters: `provider` (path).

Request body (application/json): ApiKeyIn

- `api_key`: string (8 to 500 printable ASCII characters, no spaces)

Responses: `200` overview (only the last 4 characters of a key are ever returned);
`422` `validation_error`, `key_rejected`, `quota_exceeded` or `model_unavailable`;
`503` `rate_limited`; `504` `provider_timeout`; `502` `provider_unreachable`. The last three
are temporary and the screen offers Retry. Messages never include the provider's own text.

### `DELETE /api/me/llm-providers/{provider}`

Remove Key

Parameters: `provider` (path).

Responses: `200`.

### `GET /api/projects/{project_id}/fixes`

List Fixes

Parameters: `project_id` (path).

Responses: `200`.

### `POST /api/projects/{project_id}/fixes`

Request Fixes

Parameters: `project_id` (path).

Request body (application/json): FixRequestIn

- `finding_ids`: list of string
- `provider` (optional): string or null

Responses: `202`.

### `POST /api/projects/{project_id}/fixes/{suggestion_id}/regenerate`

Regenerate

Parameters: `project_id` (path), `suggestion_id` (path).

Responses: `202`.

### `POST /api/projects/{project_id}/fixes/{suggestion_id}/reject`

Reject

Parameters: `project_id` (path), `suggestion_id` (path).

Responses: `200`.

### `POST /api/projects/{project_id}/validations`

Start Validation

Parameters: `project_id` (path).

Request body (application/json): ValidateIn

- `fix_ids`: list of integer

Responses: `202`.

### `GET /api/projects/{project_id}/validations/latest`

MK9.2: the latest validation, the approved fixes ready to deliver and the last delivery.

Parameters: `project_id` (path).

Responses: `200`.

### `POST /api/projects/{project_id}/validations/{validation_id}/approve`

Approve

Parameters: `project_id` (path), `validation_id` (path).

Request body (application/json): ApproveIn

- `fix_ids`: list of integer

Responses: `200`.

### `GET /api/projects/{project_id}/branch-exists`

E9.14: checked while the user types the new branch name.

Parameters: `project_id` (path), `name` (query).

Responses: `200`.

### `POST /api/projects/{project_id}/deliveries`

Create Delivery

Parameters: `project_id` (path).

Request body (application/json): DeliveryIn

- `type`: string
- `branch_name` (optional): string or null
- `pr_title` (optional): string or null

Responses: `201`.

### `GET /api/projects/{project_id}/deliveries/{delivery_id}/patch`

Download Patch

Parameters: `project_id` (path), `delivery_id` (path).

Responses: `200`.
