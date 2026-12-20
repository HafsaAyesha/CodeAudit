# End-to-end tests (Playwright)

The Playwright tests drive the real React frontend against the real FastAPI backend, Celery
worker, PostgreSQL and Redis. No API response is mocked. GitHub, LLM providers and email are
out of scope for now and are switched off in the E2E stack.

## What runs where

| Part | How it runs | Address |
| --- | --- | --- |
| PostgreSQL 17, database `codeaudit_e2e` | `e2e-db` in Docker, data on tmpfs | `127.0.0.1:15432` (for checks only) |
| Redis 8 | `e2e-redis` in Docker, data on tmpfs | Compose network only |
| API (FastAPI, runs `alembic upgrade head` on start) | `e2e-api` in Docker | `127.0.0.1:18000` |
| Celery worker | `e2e-worker` in Docker | Compose network only |
| Frontend (Vite dev server) | Started by Playwright, proxying `/api` to `127.0.0.1:18000` | `127.0.0.1:4173` |

Everything is defined in [`docker-compose.e2e.yml`](../../docker-compose.e2e.yml).

## Requirements

- Docker with Compose v2.
- Node 24.15 or later (`frontend/.nvmrc` pins 24.19.0: `nvm install && nvm use`).
- `npm ci` in `frontend/`, and Chromium for Playwright 1.66: `npx playwright install chromium`.
- Ports 18000, 15432 and 4173 free on 127.0.0.1.

## Commands

Run from `frontend/`:

```bash
npm run e2e:up      # build the backend image, start the four services, wait until all are healthy
npm run test:e2e    # run Playwright (starts and stops the Vite dev server itself)
npm run e2e:down    # stop and remove the E2E containers; all E2E data is gone
npm run e2e:logs    # last 200 log lines of every E2E service, for debugging
```

Reports: `frontend/playwright-report/index.html` (open with `npx playwright show-report`).
Traces, screenshots and videos of failed tests are kept in `frontend/test-results/`. Both
folders are git-ignored.

`npm run test:e2e:docker` is unchanged and runs Playwright inside a container. From there
`127.0.0.1` is the container, not your machine, so it cannot reach the E2E stack yet.

## Safety

- **Separate Compose project.** The file sets `name: codeaudit-e2e` and every script also
  passes `-p codeaudit-e2e`, so `up`, `down` and `logs` act only on the E2E containers. The
  development stack (`docker-compose.yml`) is a different project and is never touched.
- **Fixed database.** `DATABASE_URL` and `REDIS_URL` are literal values pointing at the
  `e2e-db` and `e2e-redis` services. There is no `${...}` substitution and no `env_file`, and
  `backend/.env` is excluded from the image by `backend/.dockerignore`, so no host setting can
  point the E2E stack at the development, PyTest (`codeaudit_test`) or production database.
- **Nothing persistent.** PostgreSQL and Redis keep their data on tmpfs and uploads are stored in
  the database (`STORAGE_BACKEND=database`). The project has no volumes, so `npm run e2e:down`
  (a plain `docker compose down`) removes all E2E data. `down -v` is never needed or used.
- **Startup check.** `tests/e2e/global-setup.ts` runs before any test and stops the run unless
  the API answers on `127.0.0.1:18000` and both `e2e-api` and `e2e-worker` report, through their
  own connection, that they use the `codeaudit_e2e` database and the `e2e-redis` Redis. It only
  reads.
- **No reused frontend.** Playwright always starts its own Vite server
  (`reuseExistingServer: false`), so it never talks to a dev server proxying to another backend.
- **No secrets.** GitHub, SMTP, LLM and Fernet settings are blank. The database password in the
  Compose file belongs to a throwaway local database.

## Test data and cleanup

Each test registers its own user with a unique email (`tests/e2e/support/users.ts`), so tests
do not share accounts or projects. E2E-04 to E2E-06 create their starting user, project and
completed scan through the real API (`tests/e2e/support/api.ts`); the feature each test checks is
done in the UI. Repository fixtures are small committed ZIP files under `tests/e2e/fixtures/`
(see its README). Tests run one at a time (`workers: 1`).

The E2E database and Redis live on tmpfs, so everything the tests create disappears with
`npm run e2e:down`. Nothing is deleted while the stack is up: rerunning the tests only adds new,
uniquely named users.

## Tests

The specs are grouped by module under `tests/e2e/`; `support/`, `fixtures/` and `global-setup.ts`
stay where they were. `npm run test:e2e` runs all of them; `npm run test:e2e:scope` leaves out
E2E-04, and `npx playwright test tests/e2e/<module>` runs one module's specs.

| File (under `tests/e2e/`) | Workflow |
|---|---|
| `authentication/app.spec.ts` | Smoke: the frontend reaches the real API through the Vite proxy; signed-out users are sent to login |
| `authentication/e2e-01-authentication.spec.ts` | Register, wrong password, log in, log out, protected pages redirect to login |
| `repository_integration/e2e-02-repository-upload.spec.ts` | A ZIP without Python is rejected; a valid ZIP is uploaded and listed |
| `static_analysis/e2e-03-scan-and-findings.spec.ts` | Create a project, run a real full scan, dashboard, findings, finding details |
| `outside_scope/e2e-04-triage-and-export.spec.ts` | Ignore, Ignored filter, Reopen, CSV export. Outside the 30% four-module scope (M3/M13); tagged `@outside-30-scope` |
| `repository_integration/e2e-05-version-comparison.spec.ts` | Upload version 2, rescan, fixed finding marked Fixed, others stay Open |
| `static_analysis/e2e-06-rule-configuration.spec.ts` | Disable CA-SEC-001, rescan, the rule no longer reports |

Reports: `npx playwright show-report` opens `playwright-report/`. Failed tests keep a screenshot,
a trace and a video under `test-results/`.
