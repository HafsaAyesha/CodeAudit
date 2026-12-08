# Deploying on Vercel

CodeAudit deploys as one Vercel project with two services (`vercel.json` at the repository
root):

| Service | Root | Public path | What it is |
| --- | --- | --- | --- |
| `backend` | `backend/` | `/api/*` | FastAPI app (`app.main:app`) as a Python function |
| `frontend` | `frontend/` | everything else | Vite build; unknown paths fall back to `index.html` |

There are no service bindings: the browser calls `/api` on the same domain, so the session
cookie stays first-party, and the API calls no other service.

The analysis worker (Celery) runs scans, AI fixes and validations. It is a long-running
process, so it does not run as a Vercel service; it runs from `backend/Dockerfile` on Railway
(see below). Until it runs, scans stay queued.

## 1. Import the repository

In Vercel, **Add New → Project**, import `CodeAudit`, keep the root directory as the repository
root and deploy. Vercel reads `vercel.json` and builds both services.

## 2. Add the databases

In the project, **Storage → Create Database**:

- **Neon** (Postgres). It sets `DATABASE_URL` (pooled) and `DATABASE_URL_UNPOOLED` (direct, used for
  migrations); CodeAudit accepts their `postgresql://` form.
- **Upstash for Redis**. It sets `REDIS_URL` (`rediss://`); CodeAudit adds the certificate check
  Celery requires.

## 3. Environment variables

| Variable | Value |
| --- | --- |
| `ENVIRONMENT` | `production` |
| `DATABASE_URL` | set by Neon |
| `REDIS_URL` | set by Upstash |
| `MIGRATE_ON_STARTUP` | `true`, **Production target only** (the API creates and updates its tables when it starts; previews share the database, so they must not migrate it before a merge) |
| `STORAGE_BACKEND` | `database` (archives in Postgres, shared with the worker) |
| `FERNET_KEY` | output of `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"` |
| `FRONTEND_URL` | the production URL, e.g. `https://codeaudit.vercel.app` |
| `CORS_ORIGINS` | empty (same origin) |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_USERNAME`, `SMTP_PASSWORD`, `SMTP_FROM` | Gmail: `smtp.gmail.com`, `587`, the address, its app password, `CodeAudit <address>` |
| `GITHUB_APP_*` | from [github-app.md](github-app.md), once the App is registered |

Redeploy after changing variables.

## Limits that shape the design

- **Request bodies are limited to 4.5 MB.** The browser sends ZIP archives larger than 4 MB in
  4 MB parts (`POST /api/uploads`, `PUT /api/uploads/{id}/parts/{n}`) and the API joins them, so
  the 50 MB upload limit (FR3.17) still holds.
- **Functions run at most 300 seconds on Hobby.** API requests are short; long work (scans,
  fixes, validation) always runs in the worker.
- **No release step.** `MIGRATE_ON_STARTUP` applies Alembic migrations when an API instance
  starts, under a PostgreSQL advisory lock so concurrent cold starts don't race.

## The worker on Railway

Create a Railway service from `backend/Dockerfile` with the start command
`celery -A app.workers.celery_app worker --loglevel=info --concurrency=2` and the same
`DATABASE_URL`, `REDIS_URL`, `STORAGE_BACKEND`, `FERNET_KEY`, `GITHUB_APP_*` and model variables
as the API. Give it 2 vCPU and 4 GB (OE-6). Vercel Daemons can also run it, but the Hobby
quota covers only about 9 days a month for a 2 GB instance.
