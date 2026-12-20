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

- No environment variables are needed. AI fixes (M4) are hidden in the UI; set
  `VITE_AI_FIXES_ENABLED=true` and redeploy to show them.
- No Storage (database) integrations are needed: PostgreSQL and Redis are on Railway.
- If the API's Railway domain is not `codeaudit-api.up.railway.app`, change the `/api/:path*`
  destination in `vercel.json`.

Preview deployments use the same rule, so they call the production API. They don't migrate or
change the database by themselves; they only make the requests a user makes.

## Scans without a separate worker

Until the backend moves to Railway, scans run on Vercel itself, with nothing extra to set up
or pay for:

- With `JOB_RUNNER=request` (the default when the `VERCEL` variable is set) starting a scan
  dispatches nothing. When the app shows a queued scan, it calls
  `POST /api/projects/{id}/scans/{n}/run`, and the API runs the scan within that request.
  A single `UPDATE ... WHERE status = 'QUEUED'` claims the scan, so it runs once however many
  tabs ask. The scan page polls for progress as usual.
- A Vercel function runs for at most 300 seconds on the Hobby plan, so in this mode the scan
  limit is 270 seconds instead of 30 minutes (CON-2). A longer scan fails with "Exceeded the
  270-second limit."
- A scan nobody opens stays queued until the app shows it. A scan that is never run fails as
  stale after the limit plus 10 minutes.
- Fix generation and fix validation still need the Celery worker. They are outside the
  current UI scope.

To use a worker instead (Railway), set `JOB_RUNNER=celery` on the API and run the worker
from [railway.md](railway.md). `SCAN_TIME_LIMIT_SECONDS` overrides the limit in either mode.

### Analysis tools on Vercel

Vercel adds the installed packages to `sys.path` when the function starts instead of
installing them in the interpreter's own site-packages. The static analysis tools (Bandit,
Pylint, mypy and the others) run as separate `python -s -P -m <tool>` processes, and
`PYTHONPATH` passes on the API's own import path, so they find the same packages. The
snapshot folder is never on that path (`app/persistence/static_tools/runner.py`).

### Deployments blocked on the Hobby plan

On the Hobby plan, Vercel blocks a production deployment when the commit's author is not
the project owner. A pull request merged from another GitHub account shows up in
**Deployments** as **Blocked**. Merge from the owner's account, or redeploy the latest
`main` deployment from the Vercel dashboard.
