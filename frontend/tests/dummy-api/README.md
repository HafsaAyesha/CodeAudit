# Dummy API (Playwright API testing only)

This folder is **not part of CodeAudit**. It holds a small in-memory REST API (`server.mjs`) and
Playwright API tests (`dummy-api.spec.ts`) for the AST lab's API testing requirement, which asks
for GET, POST, PUT, PATCH and DELETE. CodeAudit's backend has no PATCH endpoint, so the PATCH
cases run here instead of against the app. Nothing in `src/` or `backend/` uses these files.

| Method | Route | What it does |
| --- | --- | --- |
| GET | `/api/notes` (`?done=true`) | Lists notes, optionally filtered |
| GET | `/api/notes/:id` | One note, or 404 |
| POST | `/api/notes` | Creates a note (title required), 201 |
| PUT | `/api/notes/:id` | Replaces the whole note |
| PATCH | `/api/notes/:id` | Changes only the fields sent |
| DELETE | `/api/notes/:id` | Removes the note, 204 |
| POST | `/api/reset` | Empties the store (used by `beforeEach`) |

Run from `frontend/`:

```bash
npm run test:dummy-api
```

Playwright starts the server on `127.0.0.1:4599` itself and stops it afterwards. No browser,
Docker or CodeAudit stack is needed. The HTML report goes to `playwright-report-dummy-api/`.
