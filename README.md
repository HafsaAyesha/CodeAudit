# CodeAudit

Static analysis and LLM-assisted remediation for Python repositories.

CodeAudit scans a GitHub or uploaded Python repository with a static analysis engine, an
architecture conformance checker, an SE standards checker and an ML defect classifier,
consolidates the findings, and helps fix them with the user's own LLM provider key. Fixes are
re-checked by the analysers before they are delivered as a GitHub pull request or a patch.

The implementation follows the SRS 2.0 and the SDS (Chapter 3) for project FA23-BSE-(035,018).

Live deployment: <https://codeaudit-seven.vercel.app>

## Architecture

| Part | Technology | Hosting |
|---|---|---|
| Frontend | React 19, Vite, Axios, React Router | Vercel |
| Backend API | Python 3.12, FastAPI, SQLAlchemy, Alembic | Railway (Docker, `backend/Dockerfile`) |
| Analysis worker | Celery, same image | Railway (Docker) |
| Database | PostgreSQL 17 | Railway |
| Job queue | Redis 8 | Railway |

The browser sees one domain: Vercel serves the frontend and forwards `/api/*` to the API on
Railway, so the session cookie stays first-party. Vite's dev server does the same locally.
Scans, AI fixes and validations run in the worker; the API only queues them.

```
backend/    FastAPI app (app/), Celery worker (app/workers), Alembic migrations, ML pipeline, tests
frontend/   React app
docs/       Project documents and design references (screen mockups)
```

## Documents

| Document | What it covers |
|---|---|
| [User manual](docs/user-manual/README.md) | Using the application, with screenshots |
| [Deployment guide](docs/deployment/README.md) | Railway (API, worker, PostgreSQL, Redis), the Vercel frontend, the GitHub App and every environment variable |
| [API reference](docs/api/reference.md) | Every endpoint, generated from FastAPI ([OpenAPI JSON](docs/api/openapi.json)) |
| [Test report](docs/test-report.md) | Test results against each SRS functional requirement |
| [Analysers](docs/analysers.md) | The rules each analyser checks |
| [AI fixes](docs/ai-fixes.md) | How fixes are generated, validated and delivered |
| [ML classifier](docs/ml-classifier.md) | The defect classifier and its offline training pipeline |

Regenerate the API reference after changing routes:

```bash
cd backend && uv run python scripts/export_api_docs.py
```

## Local development

Requirements: Python 3.12+, [uv](https://docs.astral.sh/uv/), Node 22, and either Docker or local
Postgres and Redis.

```bash
# Postgres, Redis, API and worker
docker compose up --build

# or run the backend directly against local Postgres and Redis
cd backend
cp .env.example .env
uv sync
uv run alembic upgrade head
uv run uvicorn app.main:app --reload          # API on :8000, docs at /api/docs
uv run celery -A app.workers.celery_app worker  # worker, in a second terminal

# frontend
cd frontend
nvm install && nvm use                         # Node 24.19.0, required by the frontend toolchain
npm install
npm run dev                                    # http://localhost:5173
npm run e2e:up && npm run test:e2e             # real-stack E2E (docs/testing/e2e.md); Chromium: npx playwright install chromium
npm run test:e2e:docker                        # Docker Chromium; works on macOS 12 too
```

## Tests

```bash
cd backend && uv run ruff check . && uv run pytest     # needs the codeaudit_test database
cd frontend && npm run lint && npm run build && npm test
cd frontend && npm run test:e2e:docker                # pinned Playwright image, including Chromium
```

End-to-end tests against the real backend run on an isolated Docker stack with its own
`codeaudit_e2e` database: `cd frontend && npm run e2e:up && npm run test:e2e && npm run e2e:down`.
See [docs/testing/e2e.md](docs/testing/e2e.md).

Tests are grouped by category (unit, functional, business rules, integration) and module; how to run
each group is in [docs/testing/README.md](docs/testing/README.md).

CI runs both on every pull request.
