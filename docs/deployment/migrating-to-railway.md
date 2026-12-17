# Moving from Vercel, Neon and Upstash to Railway

Until December 2026 the API ran as a Vercel Python function, PostgreSQL was on Neon and Redis was
on Upstash, all from Vercel Storage. This page moves the backend to Railway as the SRS describes
(OE-3, OE-4) and keeps the frontend on Vercel. The site stays at
<https://codeaudit-seven.vercel.app> throughout.

Nothing on this page deletes the old setup until the last step, so every step before it can be
undone by reverting the `vercel.json` change.

## What moves and what doesn't

| Item | Moves? | How |
| --- | --- | --- |
| PostgreSQL data (users, repositories, archives, scans, findings, fixes) | Yes | `pg_dump` from Neon, `pg_restore` into Railway |
| Redis | No | It only holds the Celery queue and results, which are short-lived |
| Environment variables | Yes | Copied from Vercel to both Railway services, except the database ones |
| GitHub App | No change | Its callback is `https://codeaudit-seven.vercel.app/api/github/callback`, which still works because Vercel forwards `/api/*` |
| Frontend | Stays on Vercel | `vercel.json` drops the `backend` service and forwards `/api/*` to Railway |

## Before you start

- A Railway account on a plan that allows a 2 vCPU, 4 GB worker (OE-6).
- PostgreSQL 17 client tools (`pg_dump`, `pg_restore`, `psql`). `pg_dump` must be the same
  major version as Neon's server or newer. Check the server with
  `psql "$NEON_URL" -c 'show server_version'`.
- From Vercel (**Settings → Environment Variables**, Production), the values of `FERNET_KEY`,
  `SMTP_*`, `GITHUB_APP_*` and any model variables. `FERNET_KEY` must be copied exactly, or
  stored provider keys and GitHub tokens can't be read.
- Neon's direct connection string (`DATABASE_URL_UNPOOLED`), written below as `NEON_URL`.

## 1. Create the databases on Railway

Follow [railway.md](railway.md) steps 1 and 2 only: the project, `Postgres` and `Redis`. Don't add
the `api` and `worker` services yet. Railway deploys a service as soon as it is created, and the
API would then create empty tables that the copy below would clash with.

On the `Postgres` service, turn on **Settings → Networking → TCP Proxy** for the copy. Its
`DATABASE_PUBLIC_URL` variable is written below as `RAILWAY_URL`.

The live site is not affected by this step.

## 2. Copy the database

Run this right before step 4, so little or nothing is written to Neon in between. A small
project can simply pick a quiet time; nothing needs to be switched off.

```
pg_dump "$NEON_URL" --format=custom --no-owner --no-acl --file=codeaudit.dump
pg_restore --dbname="$RAILWAY_URL" --no-owner --no-acl --exit-on-error codeaudit.dump
```

`--no-owner --no-acl` leaves out Neon's own roles, which don't exist on Railway.

Check that both databases hold the same number of rows in every table:

```
COUNTS="select table_name, (xpath('/row/n/text()', query_to_xml(format('select count(*) as n from %I', table_name), false, true, '')))[1]::text::bigint as rows from information_schema.tables where table_schema = 'public' order by 1"
psql "$NEON_URL" -c "$COUNTS" > neon.txt
psql "$RAILWAY_URL" -c "$COUNTS" > railway.txt
diff neon.txt railway.txt && echo "Row counts match"
```

Also check that `alembic_version` holds the same revision on both.

## 3. Start the API and the worker

Add the `api` and `worker` services as in [railway.md](railway.md) steps 3 to 5. When the API
starts it runs `alembic upgrade head`, which does nothing because the schema came across with
the data. Check it directly:

```
curl https://codeaudit-api.up.railway.app/api/health/ready
```

Check the worker's logs for `celery@... ready`. Then turn the TCP proxy on the `Postgres`
service off again.

## 4. Point the frontend at Railway

Merge the pull request that changes `vercel.json`. Vercel redeploys the frontend, and `/api/*`
now goes to Railway. Check:

1. `https://codeaudit-seven.vercel.app/api/health/ready` answers `{"status": "ok", "database": "ok"}`.
2. Log in with an existing account (this proves the users came across).
3. Open an existing repository and its last scan.
4. Upload a small repository and run a scan. It should finish, because the worker now runs.
5. Open **Profile and Settings → GitHub** and check that the connection card still shows the
   linked account.

Scans and fixes that were left queued on the old setup stay queued, because their Celery messages
were in Upstash. Start them again from the interface.

### Undoing it

Revert the `vercel.json` pull request. Vercel redeploys the old two-service layout and the site
uses Neon again. Anything written on Railway after step 4 is not copied back.

## 5. Tidy up the old setup

After a week without problems:

1. In Vercel, remove the variables the frontend no longer needs: `DATABASE_URL`,
   `DATABASE_URL_UNPOOLED`, `REDIS_URL`, `MIGRATE_ON_STARTUP`, `STORAGE_BACKEND`, `FERNET_KEY`,
   `SMTP_*`, `GITHUB_APP_*` and the model variables.
2. Remove the Neon and Upstash integrations from Vercel Storage. **This deletes the old data and
   can't be undone**, so keep `codeaudit.dump` somewhere safe first.

Removing Neon also ends the failing preview deployments ("Resource provisioning failed"), which
came from Neon's per-preview database branches.
