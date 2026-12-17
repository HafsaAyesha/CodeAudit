# Deployment guide

CodeAudit runs as three parts:

| Part | Where | Guide |
| --- | --- | --- |
| Frontend (React) and API (FastAPI) | One Vercel project with two services | [vercel.md](vercel.md) |
| Postgres and Redis | Neon and Upstash, added from Vercel Storage | [vercel.md](vercel.md#2-add-the-databases) |
| Analysis worker (Celery) | Railway, from `backend/Dockerfile` | [vercel.md](vercel.md#the-worker-on-railway) |
| GitHub App | Registered once on GitHub | [github-app.md](github-app.md) |

The production deployment is <https://codeaudit-seven.vercel.app>. Until the worker runs, the
site works but scans, AI fixes and validations stay queued.

## Order of steps

1. Import the repository into Vercel and add Neon and Upstash ([vercel.md](vercel.md)).
2. Set the environment variables below and redeploy. The API applies its migrations when it
   starts (`MIGRATE_ON_STARTUP=true`).
3. Start the worker on Railway with the same database, Redis and key variables.
4. Register the GitHub App and add its `GITHUB_APP_*` variables to both the API and the worker
   ([github-app.md](github-app.md)).
5. Check `GET /api/health/ready`, register an account, upload a small repository and run a scan.

## Environment variables

| Variable | API | Worker | Notes |
| --- | :-: | :-: | --- |
| `ENVIRONMENT` | ✓ | ✓ | `production` |
| `DATABASE_URL` | ✓ | ✓ | Pooled Postgres URL; `postgres://` and `postgresql://` are accepted |
| `DATABASE_URL_UNPOOLED` | ✓ | | Direct URL, used for migrations when set |
| `REDIS_URL` | ✓ | ✓ | `rediss://` gets the certificate check Celery needs |
| `MIGRATE_ON_STARTUP` | ✓ | | `true` on Vercel, Production target only (previews share the database) |
| `STORAGE_BACKEND` | ✓ | ✓ | `database`, so the API and worker share archives |
| `FERNET_KEY` | ✓ | ✓ | Encrypts provider keys and GitHub tokens; must match on both |
| `FRONTEND_URL` | ✓ | ✓ | Used in reset links and GitHub callbacks. Must start with `https://` in production |
| `CORS_ORIGINS` | ✓ | | Empty or the frontend URL (same origin). In production every entry must start with `https://` |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_USERNAME`, `SMTP_PASSWORD`, `SMTP_FROM` | ✓ | | Password-reset email |
| `GITHUB_APP_ID`, `GITHUB_APP_SLUG`, `GITHUB_APP_CLIENT_ID`, `GITHUB_APP_CLIENT_SECRET`, `GITHUB_APP_PRIVATE_KEY` | ✓ | ✓ | From the GitHub App |
| `GEMINI_MODEL`, `OPENAI_MODEL`, `ANTHROPIC_MODEL`, `LLM_TIMEOUT_SECONDS` | ✓ | ✓ | Model per provider; users bring their own keys |
| `ML_MODEL_DIR`, `ML_THREADS` | | ✓ | Only with an exported model and an image built with `WITH_ML=1` ([ml-classifier.md](../ml-classifier.md)) |

`backend/.env.example` lists the same variables with local defaults.

With `ENVIRONMENT=production` the API and worker refuse to start if `FRONTEND_URL`, any
`CORS_ORIGINS` entry, `GITHUB_API_URL` or `GITHUB_WEB_URL` is not an `https://` address (SEC-2).
The error names the setting. Leaving `CORS_ORIGINS` unset in production fails too, because its
default is `http://localhost:5173`: set it to empty or to the frontend URL.

## Running it yourself with Docker

`docker compose up --build` at the repository root starts Postgres, Redis, the API and the
worker from the same image. Run the frontend with `npm run dev` in `frontend/`, or build it and
serve it behind any proxy that forwards `/api/*` to the API.
