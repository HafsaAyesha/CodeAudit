# Deployment guide

CodeAudit is hosted as the SRS describes it (OE-3, OE-4): the API, the analysis worker,
PostgreSQL and Redis run on Railway, and the React frontend runs on Vercel.

| Part | Where | Guide |
| --- | --- | --- |
| API (FastAPI) | Railway service `api`, from `backend/Dockerfile` | [railway.md](railway.md) |
| Analysis worker (Celery) | Railway service `worker`, same image | [railway.md](railway.md#4-the-worker-service) |
| PostgreSQL 17 and Redis 8 | Railway, on the project's private network | [railway.md](railway.md#2-postgresql-and-redis) |
| Frontend (React) | Vercel, which forwards `/api/*` to the Railway API | [vercel.md](vercel.md) |
| GitHub App | Registered once on GitHub | [github-app.md](github-app.md) |

The production site is <https://codeaudit-seven.vercel.app>. The browser only ever talks to
that domain: Vercel forwards `/api/*` to the API on Railway, so the session cookie stays
first-party and the GitHub App's callback URL (`FRONTEND_URL/api/github/callback`) does not
change.

Moving an existing Vercel, Neon and Upstash deployment to this layout is described in
[migrating-to-railway.md](migrating-to-railway.md).

## Order of steps

1. Create the Railway project with PostgreSQL and Redis ([railway.md](railway.md)).
2. Add the `api` service, set the variables below and give it the public domain
   `codeaudit-api.up.railway.app`. The API applies its migrations when it starts.
3. Add the `worker` service with the same variables.
4. Import the repository into Vercel for the frontend ([vercel.md](vercel.md)).
5. Register the GitHub App and add its `GITHUB_APP_*` variables to both Railway services
   ([github-app.md](github-app.md)).
6. Check `GET /api/health/ready` through the Vercel domain, register an account, upload a small
   repository and run a scan.

## Environment variables

All of these are set on Railway. The Vercel frontend needs none.

| Variable | API | Worker | Notes |
| --- | :-: | :-: | --- |
| `ENVIRONMENT` | ✓ | ✓ | `production` |
| `DATABASE_URL` | ✓ | ✓ | `${{Postgres.DATABASE_URL}}` (private network); `postgres://` and `postgresql://` are accepted |
| `REDIS_URL` | ✓ | ✓ | `${{Redis.REDIS_URL}}` (private network) |
| `STORAGE_BACKEND` | ✓ | ✓ | `database`, so the API and worker share archives |
| `FERNET_KEY` | ✓ | ✓ | Encrypts provider keys and GitHub tokens; must match on both |
| `FRONTEND_URL` | ✓ | ✓ | `https://codeaudit-seven.vercel.app`; used in reset links and GitHub callbacks. Must start with `https://` in production |
| `CORS_ORIGINS` | ✓ | | Set it, to empty: the browser reaches the API through the frontend's domain. In production every entry must start with `https://` |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_USERNAME`, `SMTP_PASSWORD`, `SMTP_FROM` | ✓ | | Password-reset email |
| `GITHUB_APP_ID`, `GITHUB_APP_SLUG`, `GITHUB_APP_CLIENT_ID`, `GITHUB_APP_CLIENT_SECRET`, `GITHUB_APP_PRIVATE_KEY` | ✓ | ✓ | From the GitHub App |
| `GEMINI_MODEL`, `OPENAI_MODEL`, `ANTHROPIC_MODEL`, `LLM_TIMEOUT_SECONDS` | ✓ | ✓ | Model per provider; users bring their own keys |
| `ML_MODEL_DIR`, `ML_THREADS` | | ✓ | Only with an exported model and an image built with `WITH_ML=1` ([ml-classifier.md](../ml-classifier.md)) |

`DATABASE_URL_UNPOOLED` and `MIGRATE_ON_STARTUP` are not needed on Railway: the database
connection is direct, and the image's start command runs `alembic upgrade head` before the API
starts. `backend/.env.example` lists the same variables with local defaults.

With `ENVIRONMENT=production` the API and worker refuse to start if `FRONTEND_URL`, any
`CORS_ORIGINS` entry, `GITHUB_API_URL`, `GITHUB_WEB_URL`, `GEMINI_API_URL`, `OPENAI_API_URL` or
`ANTHROPIC_API_URL` is not an `https://` address (SEC-2, CI-2). The three LLM addresses default
to the providers' own `https://` endpoints, so they only matter if you override them.
The error names the setting. Leaving `CORS_ORIGINS` unset in production fails too, because its
default is `http://localhost:5173`: set it to empty or to the frontend URL.

## Running it yourself with Docker

`docker compose up --build` at the repository root starts Postgres 17, Redis 8, the API and the
worker from the same image, the same layout as Railway. Run the frontend with `npm run dev` in
`frontend/`, or build it and serve it behind any proxy that forwards `/api/*` to the API.
