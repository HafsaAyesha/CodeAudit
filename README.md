# CodeAudit

Static analysis and LLM-assisted remediation for Python repositories.

CodeAudit scans a GitHub or uploaded Python repository with a static analysis engine, an
architecture conformance checker, an SE standards checker and an ML defect classifier,
consolidates the findings, and helps fix them with the user's own LLM provider key. Fixes are
re-checked by the analysers before they are delivered as a GitHub pull request or a patch.

The implementation follows the SRS 2.0 and the SDS (Chapter 3) for project FA23-BSE-(035,018).

## Architecture

| Part | Technology | Hosting |
|---|---|---|
| Frontend | React 19, Vite, Axios, React Router | Vercel |
| Backend API | Python 3.12, FastAPI, SQLAlchemy, Alembic | Railway (Docker) |
| Analysis worker | Celery, same image as the API | Railway (Docker) |
| Database | PostgreSQL 17 | Railway |
| Job queue | Redis 8 | Railway |

The browser only talks to the frontend origin: Vercel rewrites `/api/*` to the backend, so the
session cookie stays first-party. Vite's dev server does the same locally.

```
backend/    FastAPI app (app/), Celery worker (app/worker), Alembic migrations, tests
frontend/   React app
docs/       Design references (screen mockups) and project documents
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
uv run celery -A app.worker.celery_app worker  # worker, in a second terminal

# frontend
cd frontend
npm install
npm run dev                                    # http://localhost:5173
```

## Tests

```bash
cd backend && uv run ruff check . && uv run pytest     # needs the codeaudit_test database
cd frontend && npm run lint && npm run build && npm test
```

CI runs both on every pull request.
