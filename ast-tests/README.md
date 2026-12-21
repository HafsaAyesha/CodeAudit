# ast-tests: Playwright testing framework for CodeAudit

AST Final Lab Project. This folder is a complete automated testing framework for CodeAudit
(our FYP), built with Playwright and TypeScript. It is **separate from the application**:
nothing in `frontend/` or `backend/` imports it, and it has its own `package.json`.

## Folder layout

```
ast-tests/
├── playwright.config.ts    projects (browsers, devices, API), reporters, evidence, web servers
├── pages/                  Page Object Model: one class per page or component
├── fixtures/               custom fixtures (page objects, a ready project, a scanned project)
├── helpers/                small helpers: test users, sign-up code, API setup calls
├── test-data/              JSON and CSV for data-driven tests, mock data, sample ZIPs
├── dummy-api/server.mjs    tiny REST API used only for the PATCH tests
├── tests/                  the test scripts, numbered by topic
│   ├── auth.setup.ts       logs in once and saves the session
│   ├── 01 … 13             one file per lab topic (see the map below)
│   ├── api-*.spec.ts       API tests (no browser)
│   ├── seed.spec.ts        start page for the AI agents
│   └── ai-generated/       tests written by the Playwright generator agent
├── specs/                  test plans written by the Playwright planner agent
├── .claude/agents/         planner, generator and healer agent definitions
├── .mcp.json               Playwright MCP servers
├── codegen/                how the Codegen recording was made
└── docs/                   test cases, RTM, results, defects, AI comparison, report outline
```

The CI workflow is `../.github/workflows/ast-tests.yml` (GitHub only reads workflows from there).

## Where each lab requirement is covered

| Requirement | Where |
| --- | --- |
| Fundamental Playwright testing | `playwright.config.ts`, all of `tests/` |
| Locators (CSS and XPath) | `tests/01-locators.spec.ts`, XPath also in `pages/ProjectsPage.ts`, `pages/RegisterPage.ts` |
| Actions | `tests/02-actions.spec.ts` |
| Assertions (toBeVisible, toBeHidden …) | `tests/03-assertions.spec.ts` |
| Auto-waiting and synchronization | `tests/04-waiting.spec.ts` (waitForResponse, waitForURL, waitForRequest, expect.poll) |
| Navigation | `tests/05-navigation.spec.ts` |
| Test hooks | `tests/06-hooks.spec.ts` (beforeAll, beforeEach, afterEach, afterAll) |
| Groups and tags | `test.describe` in every file; tags `@smoke`, `@regression`, `@api`, `@mocked`, `@visual`, `@responsive`, `@auth`, `@e2e`, `@codegen` |
| Codegen | `tests/13-codegen-recorded.spec.ts`, `codegen/README.md` |
| Screenshots and video | `use.screenshot: 'on'`, `use.video: 'on'`, trace on retry; extra screenshots attached in `06-hooks` |
| HTML report | `reporter: html` → `playwright-report/` |
| Page Object Model | `pages/` (8 classes), used through `fixtures/test-fixtures.ts`; full journey in `tests/07-pom-end-to-end.spec.ts` |
| Built-in and custom fixtures | built-in `page`, `context`, `browser`, `request`; custom in `fixtures/test-fixtures.ts` |
| Data-driven testing | `tests/08-data-driven.spec.ts` with `test-data/*.json` and `test-data/password-rules.csv` |
| Authentication and session | `tests/auth.setup.ts` (storageState), `tests/09-auth-session.spec.ts` |
| Network interception and mocking | `tests/10-network-mocking.spec.ts` |
| API testing (GET, POST, PUT, PATCH, DELETE) | `tests/api-codeaudit.spec.ts` (real API), `tests/api-dummy.spec.ts` (PATCH) |
| Visual regression | `tests/11-visual.spec.ts` and its `-snapshots/` baselines |
| Cross-browser | `chromium`, `firefox`, `webkit` projects |
| Responsive design | `mobile` (Pixel 7) and `tablet` (iPad Mini) projects, `tests/12-responsive.spec.ts` |
| CI/CD with GitHub Actions | `../.github/workflows/ast-tests.yml` |
| Playwright and AI, MCP, planner, generator, healer | `.mcp.json`, `.claude/agents/`, `tests/seed.spec.ts`, `docs/AI-AGENTS.md` |
| Manual vs AI-generated comparison | `docs/AI-COMPARISON.md` |
| Test case design | `docs/TEST-CASES.md` |
| RTM | `docs/RTM.md` |
| Execution results and analysis | `docs/RESULTS.md` |
| Defect reporting | `docs/DEFECTS.md` |
| Final report | `docs/REPORT-OUTLINE.md` |

## How to run

The tests need the real CodeAudit backend (API, worker, PostgreSQL, Redis) on port 18000.
Playwright starts the frontend (port 4174) and the dummy API (port 4599) by itself.

```bash
# 1. Start the backend test stack (from the repository root, needs Docker)
docker compose -p codeaudit-e2e -f docker-compose.e2e.yml up -d --build --wait

# 2. Install once
cd frontend && npm ci && cd ..
cd ast-tests && npm ci && npx playwright install --with-deps

# 3. Run
npm test                      # everything: 3 browsers, phone, tablet, API
npm run test:smoke            # only @smoke
npm run test:regression       # only @regression
npm run test:api              # only the API tests
npm run test:chromium         # one browser
npm run test:responsive       # phone and tablet
npm run report                # open the HTML report

# 4. Stop the stack
docker compose -p codeaudit-e2e -f ../docker-compose.e2e.yml down
```

New accounts must enter an emailed code. In the test stack email is off and the backend writes
each email to its log, so `helpers/email.ts` reads the code from `docker compose logs`. If you
run the backend another way, set `AST_API_LOG` to the path of its log file.

**Visual baselines** were made in Playwright's Docker image (`mcr.microsoft.com/playwright:v1.66.0-noble`),
which CI also uses. Fonts differ between machines, so on Windows or macOS the visual tests can
fail until you run `npm run update-snapshots` on that machine.
