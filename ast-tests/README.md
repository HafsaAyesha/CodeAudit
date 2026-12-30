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
├── tests/                     TEST SCRIPTS
│   ├── fundamentals/          ONE NUMBERED FILE PER LAB TOPIC
│   │   ├── 00-login-once.setup.ts              logs in once, saves the session for the others
│   │   ├── 01-locators-css-xpath.spec.ts
│   │   ├── 02-actions.spec.ts
│   │   ├── 03-assertions.spec.ts
│   │   ├── 04-auto-waiting.spec.ts
│   │   ├── 05-navigation.spec.ts
│   │   ├── 06-test-hooks.spec.ts
│   │   ├── 07-groups-and-tags.spec.ts
│   │   ├── 08-codegen-recorded.spec.ts         + 08-codegen-how-to-record.md
│   │   ├── 09-screenshots-and-video.spec.ts
│   │   ├── 10-html-report.spec.ts
│   │   ├── 11-page-object-model.spec.ts
│   │   ├── 12-fixtures.spec.ts
│   │   ├── 13-data-driven.spec.ts
│   │   ├── 14-authentication-session.spec.ts
│   │   ├── 15-network-mocking.spec.ts
│   │   ├── 16-api-testing-codeaudit.spec.ts    CodeAudit REST API
│   │   ├── 16-api-testing-dummy.spec.ts        dummy API, for PATCH
│   │   ├── 17-visual-regression.spec.ts        + baseline images in the folder beside it
│   │   ├── 18-cross-browser.spec.ts
│   │   └── 19-responsive-design.spec.ts
│   └── playwright-and-ai/     PLAYWRIGHT AND AI, ONE NUMBER PER TOPIC (see its README.md)
│       ├── 00-seed.spec.ts                     the page the agents start from
│       ├── 01-playwright-mcp.md
│       ├── 02-planner-agent-test-plan.md
│       ├── 03-generator-agent-*.spec.ts        four generated tests
│       ├── 04-healer-agent-healed.spec.ts      + 04-healer-agent-report.md
│       └── 05-comparison-manual.spec.ts        + 05-comparison-manual-vs-ai.md
│
├── .claude/agents/            planner, generator and healer agent definitions
├── .mcp.json                  Playwright MCP servers
│
└── docs/                      DOCUMENTATION
    ├── 1-test-design/         TEST-CASES.md, RTM.md
    ├── 2-results/             RESULTS.md, DEFECTS.md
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
| Locators (CSS and XPath) | `tests/fundamentals/01-locators-css-xpath.spec.ts`; XPath also in `pages/ProjectsPage.ts`, `pages/RegisterPage.ts` |
| Actions | `tests/fundamentals/02-actions.spec.ts` |
| Assertions (toBeVisible, toBeHidden …) | `tests/fundamentals/03-assertions.spec.ts` |
| Auto-waiting and synchronization | `tests/fundamentals/04-auto-waiting.spec.ts` |
| Navigation | `tests/fundamentals/05-navigation.spec.ts` |
| Test hooks | `tests/fundamentals/06-test-hooks.spec.ts` |
| Groups and tags | `tests/fundamentals/07-groups-and-tags.spec.ts`; also used in every file |
| Codegen | `tests/fundamentals/08-codegen-recorded.spec.ts` |
| Screenshots and video | `playwright.config.ts` (`screenshot`, `video`, `trace`); `tests/fundamentals/09-screenshots-and-video.spec.ts` |
| HTML report | `playwright.config.ts` (`reporter: html`) → `playwright-report/`; `tests/fundamentals/10-html-report.spec.ts` |
| Page Object Model | `pages/`, used through `fixtures/`; `tests/fundamentals/11-page-object-model.spec.ts` |
| Built-in and custom fixtures | `fixtures/test-fixtures.ts`; `tests/fundamentals/12-fixtures.spec.ts` |
| Data-driven testing | `tests/fundamentals/13-data-driven.spec.ts` + `test-data/users/` |
| Authentication and session | `tests/fundamentals/00-login-once.setup.ts`, `tests/fundamentals/14-authentication-session.spec.ts` |
| Network interception and mocking | `tests/fundamentals/15-network-mocking.spec.ts` |
| API testing (GET, POST, PUT, PATCH, DELETE) | `tests/fundamentals/16-api-testing-*.spec.ts` (+ `dummy-api/` for PATCH) |
| Visual regression | `tests/fundamentals/17-visual-regression.spec.ts` |
| Cross-browser | `chromium`, `firefox`, `webkit` projects in `playwright.config.ts`; `tests/fundamentals/18-cross-browser.spec.ts` |
| Responsive design | `mobile` and `tablet` projects; `tests/fundamentals/19-responsive-design.spec.ts` |
| CI/CD with GitHub Actions | `../.github/workflows/ast-tests.yml` |
| Playwright and AI, MCP, planner, generator, healer | `.mcp.json`, `.claude/agents/`, `tests/playwright-and-ai/` |
| Manual vs AI-generated comparison | `tests/playwright-and-ai/05-comparison-manual-vs-ai.md` |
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
npm test                      # everything: 3 browsers, phone, tablet, API
npm run test:smoke            # only @smoke
npm run test:regression       # only @regression
npm run test:api              # only the API tests
npm run test:chromium         # one browser
npm run test:responsive       # phone and tablet
npm run test:ai               # Playwright and AI (works without the backend)
npx playwright test 05-navigation  # one topic, by file name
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
