# Deploying the backend on Railway

One Railway project holds the whole backend (SRS OE-3, OE-4):

| Service | Source | Start command | Public |
| --- | --- | --- | --- |
| `Postgres` | Railway PostgreSQL template, version 17 | (template) | No |
| `Redis` | Railway Redis template, version 8 | (template) | No |
| `api` | This repository, root directory `backend`, `Dockerfile` | the image's default (migrations, then Uvicorn) | Yes, `codeaudit-api.up.railway.app` |
| `worker` | This repository, root directory `backend`, `Dockerfile` | `celery -A app.workers.celery_app worker --loglevel=info --concurrency=2` | No |

The services talk over Railway's private network (`*.railway.internal`), which is encrypted, so
the database and Redis have no public address in normal use.

Settings are made in the Railway dashboard. The repository has no `railway.json`: Railway has
deprecated Config as Code files (`railway.json`, `railway.toml`) in favour of settings on
each service.

## 1. Create the project

In Railway, **New Project → Empty Project**, and name it `codeaudit`.

## 2. PostgreSQL and Redis

1. **Create → Database → PostgreSQL**. Check the version on the service's **Settings** page
   (the image tag); use `postgres:17` or later 17.x, as OE-4 requires.
2. **Create → Database → Redis**. Use the `redis:8` image.
3. Leave both without a public TCP proxy. It is only switched on for a short time to load data
   during a migration ([migrating-to-railway.md](migrating-to-railway.md)).

## 3. The API service

1. **Create → GitHub Repo → `CodeAudit`**, and rename the service to `api`.
2. **Settings → Source**: root directory `backend`. Railway finds `backend/Dockerfile` and builds
   with it.
3. **Settings → Build → Watch paths**: `/backend/**`, so frontend or docs changes don't rebuild it.
4. **Settings → Deploy**: leave the start command empty (the image runs `alembic upgrade head`,
   then Uvicorn on `$PORT`). Health check path `/api/health/ready`, timeout 300 seconds.
   Restart policy **On failure**.
5. **Settings → Networking → Generate Domain**, and change the name to
   `codeaudit-api.up.railway.app`. If that name is taken, pick another and change the
   destination in `vercel.json` to match.
6. **Variables**: the ones in the [deployment guide](README.md#environment-variables), with
   references for the databases:

   ```
   DATABASE_URL=${{Postgres.DATABASE_URL}}
   REDIS_URL=${{Redis.REDIS_URL}}
   ```

Keep one replica: migrations run when the container starts, and one instance is enough for
the SRS load targets.

## 4. The worker service

1. **Create → GitHub Repo → `CodeAudit`** again, and rename the service to `worker`.
2. Root directory `backend` and watch paths `/backend/**`, as for the API.
3. **Settings → Deploy → Custom start command**:
   `celery -A app.workers.celery_app worker --loglevel=info --concurrency=2`. No health check
   and no public domain.
4. **Settings → Resources**: 2 vCPU and 4 GB of memory (OE-6).
5. **Variables**: the same as the API except `SMTP_*` and `CORS_ORIGINS`. Use the same
   `FERNET_KEY`, or the worker can't read stored provider keys and GitHub tokens.

For the ML Defect Classifier, add a volume to the worker (for example at `/models`), copy an
export there, set `ML_MODEL_DIR` and build with `WITH_ML=1` ([ml-classifier.md](../ml-classifier.md)).

## 5. Check it

```
curl https://codeaudit-api.up.railway.app/api/health/ready
curl https://codeaudit-seven.vercel.app/api/health/ready
```

Both should answer `{"status": "ok", "database": "ok"}`, the second one through Vercel.
The worker's logs should show `celery@... ready` and the queues it listens on.

## Limits that shape the design

- **Uploads in parts.** Archives over 4 MB are still sent in 4 MB parts (`POST /api/uploads`,
  `PUT /api/uploads/{id}/parts/{n}`), so each request stays small while it passes through
  Vercel to Railway. The 50 MB limit (FR3.17) still holds.
- **Long work runs in the worker.** API requests are short; scans, fixes and validations always
  run in Celery.
