# ast-tests: Playwright testing framework for CodeAudit

AST Final Lab Project. This folder is a complete automated testing framework for CodeAudit
(our FYP), built with Playwright and TypeScript. It is **separate from the application**:
nothing in `frontend/` or `backend/` imports it, and it has its own `package.json`.

## Folder layout

```
ast-tests/
├── README.md                  this guide
├── playwright.config.ts       browsers, devices, API project, reporters, evidence, web servers
├── package.json               scripts: npm test, test:smoke, test:api, report, codegen …
│
├── pages/                     PAGE OBJECT MODEL: one class per page or component
│   ├── LoginPage.ts  RegisterPage.ts  ProjectsPage.ts  ProjectFormPage.ts
│   ├── LocalRepositoriesPage.ts  DashboardPage.ts  FindingsPage.ts  ProfilePage.ts
│   └── Sidebar.ts             (component on every signed-in page)
├── fixtures/test-fixtures.ts  CUSTOM FIXTURES: page objects, a ready project, a scanned project
├── helpers/                   test users, emailed sign-up code, API setup calls
├── test-data/                 DATA for the tests
│   ├── users/                 invalid-logins.json, wrong-credentials.json, password-rules.csv
│   ├── repositories/          sample ZIPs to upload
│   └── mocks/                 fake API answers for mocking and visual tests
├── mock-backend/              stand-in for the CodeAudit backend, so no Docker is needed
├── dummy-api/server.mjs       tiny REST API for the PATCH tests (not part of CodeAudit)
│
├── tests/                     TEST SCRIPTS, one folder per lab topic
│   ├── setup/                 auth.setup.ts: logs in once, saves the session
│   ├── fundamentals/          01 locators, 02 actions, 03 assertions, 04 waiting, 05 navigation
│   ├── hooks/                 beforeAll / beforeEach / afterEach / afterAll
│   ├── pom/                   the main user journey written only with page objects
│   ├── data-driven/           tests generated from the JSON and CSV files
│   ├── auth/                  authentication and session management
│   ├── network-mocking/       page.route: fake, change, delay and block requests
│   ├── api/                   CodeAudit REST API + dummy API (GET POST PUT PATCH DELETE)
│   ├── visual/                screenshot comparison + baseline images
│   ├── responsive/            phone and tablet layouts
│   ├── codegen/               the Codegen recording and how to make it
│   └── ai/                    seed.spec.ts for the AI agents, generated/ for their tests
│
├── specs/                     test plans written by the Playwright planner agent
├── .claude/agents/            planner, generator and healer agent definitions
├── .mcp.json                  Playwright MCP servers
│
└── docs/                      DOCUMENTATION
    ├── 1-test-design/         TEST-CASES.md, RTM.md
    ├── 2-results/             RESULTS.md, DEFECTS.md
    ├── 3-ai/                  AI-AGENTS.md (how to run MCP and the agents), AI-COMPARISON.md
    └── 4-final-report/        REPORT-OUTLINE.md, screenshots/ (evidence from the test run)
```

The CI workflow is `../.github/workflows/ast-tests.yml` (GitHub only reads workflows from there).
Generated output (`playwright-report/`, `test-results/`, `.auth/`) is not committed.

## Where each lab requirement is covered

The full check, with what the code shows for each requirement, is in
[docs/1-test-design/RTM.md](docs/1-test-design/RTM.md).

| Requirement | Where |
| --- | --- |
| Fundamental Playwright testing | `playwright.config.ts`, all of `tests/` |
| Locators (CSS and XPath) | `tests/fundamentals/01-locators.spec.ts`; XPath also in `pages/ProjectsPage.ts`, `pages/RegisterPage.ts` |
| Actions | `tests/fundamentals/02-actions.spec.ts` |
| Assertions (toBeVisible, toBeHidden …) | `tests/fundamentals/03-assertions.spec.ts` |
| Auto-waiting and synchronization | `tests/fundamentals/04-waiting.spec.ts` |
| Navigation | `tests/fundamentals/05-navigation.spec.ts` |
| Test hooks | `tests/hooks/` |
| Groups and tags | `test.describe` and tags in every file |
| Codegen | `tests/codegen/` |
| Screenshots and video | `playwright.config.ts` (`screenshot`, `video`, `trace`); `tests/hooks/` attaches extra screenshots |
| HTML report | `playwright.config.ts` (`reporter: html`) → `playwright-report/` |
| Page Object Model | `pages/`, used through `fixtures/`; `tests/pom/` |
| Built-in and custom fixtures | `fixtures/test-fixtures.ts` |
| Data-driven testing | `tests/data-driven/` + `test-data/users/` |
| Authentication and session | `tests/setup/`, `tests/auth/` |
| Network interception and mocking | `tests/network-mocking/` |
| API testing (GET, POST, PUT, PATCH, DELETE) | `tests/api/` (+ `dummy-api/` for PATCH) |
| Visual regression | `tests/visual/` |
| Cross-browser | `chromium` runs every UI test; `firefox` runs the `@cross-browser` tests (`npm run test:cross-browser`) |
| Responsive design | `mobile` and `tablet` projects; `tests/responsive/` |
| CI/CD with GitHub Actions | `../.github/workflows/ast-tests.yml` |
| Playwright and AI, MCP, planner, generator, healer | `.mcp.json`, `.claude/agents/`, `tests/ai/`, `specs/`, `docs/3-ai/AI-AGENTS.md` |
| Manual vs AI-generated comparison | `docs/3-ai/AI-COMPARISON.md` |
| Test case design | `docs/1-test-design/TEST-CASES.md` |
| RTM | `docs/1-test-design/RTM.md` |
| Execution results and analysis | `docs/2-results/RESULTS.md` |
| Defect reporting | `docs/2-results/DEFECTS.md` |
| Final report | `docs/4-final-report/` |

## How to run

You need only [Node.js](https://nodejs.org/) 24.15 or later (and Git to download the project).
Docker, WSL, Python, PostgreSQL and Redis are **not** needed. On Windows use the Command Prompt.

```bash
# 1. Install once (start in the main project folder)
cd frontend
npm ci
cd ../ast-tests
npm ci
npx playwright install chromium firefox

# 2. Windows and macOS only, once: make the visual baselines for this computer
npm run update-snapshots

# 3. Run (in ast-tests)
npm test                      # everything: Chrome, Firefox check, phone, tablet, API
npm run report                # open the HTML report
```

| Command | Runs |
| --- | --- |
| `npm run test:smoke` / `npm run test:regression` | one tag |
| `npm run test:chromium` | Chrome only |
| `npm run test:cross-browser` | the Firefox check |
| `npm run test:responsive` | phone and tablet |
| `npm run test:api` | API tests |
| `npx playwright test -g TC-LOC-01` | one test case by its ID |

Playwright starts and stops everything itself: the frontend (port 4174), the mock backend (4600)
and the dummy API (4599).

## The mock backend: what it does and does not test

The browser opens the **real CodeAudit frontend**. Behind it, `mock-backend/server.mjs` stands in
for the CodeAudit backend. It keeps its data in memory and gives answers recorded from the real
backend (same fields, status codes and messages). A call it does not know gets a 501 error that
names the call, so a missing part cannot look like a pass.

So a pass in this mode proves that the frontend works. It does **not** prove that the backend works:

- TC-API-01 to TC-API-12 check the mock's answers, not FastAPI and PostgreSQL.
- Tests that scan (TC-ACT-04, TC-AST-03, TC-WAIT-04, TC-POM-01) use `mock-backend/scanner.mjs`,
  which knows only the two rules the sample repository breaks. The real analysers do not run.

## Run against the real backend (optional)

The same tests also run against the real backend, started in any way you like. Set two variables:
`AST_BACKEND_URL` (where the API is) and `AST_API_LOG` (its log file, because the tests read the
emailed sign-up codes from it). The mock backend is then not started.

```bash
export AST_BACKEND_URL=http://127.0.0.1:18000
export AST_API_LOG=api.log
npm test
```

## Special requirements

| Test cases | Needs |
| --- | --- |
| TC-VIS-01 to 03 | Baseline images made on the same operating system. Linux images are included. On Windows and macOS run `npm run update-snapshots` once and look at the new images. |
| TC-AST-01 and TC-AUTH-06 (Firefox run) | Playwright's Firefox: `npx playwright install firefox`. |
| TC-RES-06 and TC-RES-07 on the phone | Nothing, but they are **expected to fail** (defect DEF-01), so Playwright counts them as passed. |
| TC-API-01 to 12, and the scan tests above | The real backend, if you want to test the backend itself. |
| Recording again with Codegen (TC-CG-01) or with the AI agents (TC-AI-02 to 04) | A person at the computer; the agents also need an AI client. The recorded tests run without this. |
