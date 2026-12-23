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

The tests need the real CodeAudit backend (API, worker, PostgreSQL, Redis) on port 18000.
Playwright starts the frontend (port 4174) and the dummy API (port 4599) by itself.

```bash
# 1. Start the backend test stack (from the repository root, needs Docker)
docker compose -p codeaudit-e2e -f docker-compose.e2e.yml up -d --build --wait

# 2. Install once
cd frontend && npm ci && cd ..
cd ast-tests && npm ci && npx playwright install --with-deps

# 3. Run
npm test                      # everything: Chrome, Firefox check, phone, tablet, API
npm run test:smoke            # only @smoke
npm run test:regression       # only @regression
npm run test:api              # only the API tests
npm run test:chromium         # one browser
npm run test:responsive       # phone and tablet
npx playwright test tests/api # one folder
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
