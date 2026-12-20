# Deploying the frontend on Vercel

The React frontend is the only part of CodeAudit on Vercel. `vercel.json` at the repository
root defines one service and two public rules:

| Path | Goes to |
| --- | --- |
| `/api/*` | The API on Railway, `https://codeaudit-api.up.railway.app/api/*` (an external rewrite) |
| everything else | The `frontend` service (Vite build in `frontend/`; unknown paths fall back to `index.html`) |

Because the browser calls `/api` on the frontend's own domain, the session cookie stays
first-party and the frontend needs no API URL or environment variable. Vercel forwards
`X-Forwarded-For`, `X-Forwarded-Host` and `X-Forwarded-Proto` to Railway, and `vercel.json`
marks every `/api/*` response `Cache-Control: no-store` so nothing personal is cached at the edge.

## 1. Import the repository

In Vercel, **Add New → Project**, import `CodeAudit`, keep the root directory as the repository
root and deploy. Vercel reads `vercel.json` and builds the frontend.

## 2. Settings

- No environment variables are needed.
- No Storage (database) integrations are needed: PostgreSQL and Redis are on Railway.
- If the API's Railway domain is not `codeaudit-api.up.railway.app`, change the `/api/:path*`
  destination in `vercel.json`.

Preview deployments use the same rule, so they call the production API. They don't migrate or
change the database by themselves; they only make the requests a user makes.

## Background jobs without a separate worker

Until the backend moves to Railway, scans, fix generation and fix validation run on Vercel
itself. Nothing extra needs to be set up or paid for:

- On Vercel (the `VERCEL` variable is set), Celery sends jobs to **Vercel Queues**
  (`vercel://`) instead of Redis. The build turns `app.workers.vercel:app`
  (`[[tool.vercel.subscribers]]` in `backend/pyproject.toml`) into a private, queue-triggered
  function. Each job runs in one invocation of it. See
  [Celery on Vercel](https://vercel.com/docs/frameworks/backend/celery).
- A function runs for at most 300 seconds on the Hobby plan, so on Vercel the scan and
  validation limit is 270 seconds instead of 30 minutes (CON-2). A scan that runs longer
  fails with "Exceeded the 270-second limit."
- Vercel Queues is in Beta on all plans. The Hobby plan includes the first 1,000,000 queue
  operations.

Setting `JOB_BROKER_URL` (for example to the Redis URL) or `SCAN_TIME_LIMIT_SECONDS` overrides
these defaults. When a Railway worker takes over, set `JOB_BROKER_URL` to its Redis URL on the
API and remove the subscriber from `pyproject.toml`.
