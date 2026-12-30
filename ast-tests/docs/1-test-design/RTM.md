# Requirements Traceability Matrix (RTM)

Two views: the AST lab requirements, and CodeAudit's own SRS functional requirements (FR).
Test case IDs are defined in [TEST-CASES.md](TEST-CASES.md). Status comes from the run in
[RESULTS.md](../2-results/RESULTS.md).

## 1. Lab requirement → implementation → test cases

Checked against the code and the run on 23 December 2026. **Met** = the code does it and the tests pass.

| # | Lab requirement | Folder / file | What the code shows | Test cases | Verdict |
| --- | --- | --- | --- | --- | --- |
| L1 | Fundamental Playwright testing | `playwright.config.ts`, `tests/` | `@playwright/test` runner, config, 81 tests in 20 files (90 runs across the projects) | all | Met |
| L2 | Locators (CSS and XPath) | `tests/fundamentals/01-locators.spec.ts`, `pages/` | CSS: tag.class, attribute, descendant, class lists. XPath: `text()`, `@attr`, `contains()`, `normalize-space()`, `following-sibling` axis. Also role/label/text, `filter`, `first`. XPath in `ProjectsPage.card()` and `RegisterPage.fieldError()` | TC-LOC-01…04 | Met |
| L3 | Actions | `tests/fundamentals/02-actions.spec.ts` | `fill`, `clear`, `pressSequentially`, `press`, `keyboard.type`, `click`, `hover`, `check`, `uncheck`, `selectOption`, `setInputFiles`, Escape key | TC-ACT-01…04, TC-AST-03 | Met |
| L4 | Assertions (toBeVisible, toBeHidden …) | `tests/fundamentals/03-assertions.spec.ts` (and every file) | 25 kinds, incl. `toBeVisible` (54 uses), `toBeHidden` (9), `toHaveText`, `toHaveURL`, `toHaveTitle`, `toHaveValue`, `toHaveAttribute`, `toHaveClass`, `toBeChecked`, `toBeEnabled`, `toBeFocused`, `toBeEmpty`, `toBeInViewport`, `not.`, `expect.soft` | TC-AST-01…03 | Met |
| L5 | Auto-waiting and synchronization | `tests/fundamentals/04-waiting.spec.ts` | `waitForResponse`, `waitForURL` (7 uses), `waitForRequest`, `expect.poll`, `locator.waitFor`; no fixed sleeps in UI tests | TC-WAIT-01…05 | Met |
| L6 | Navigation | `tests/fundamentals/05-navigation.spec.ts` | `goto`, link clicks, `goBack`, `goForward`, `reload`, redirects, 404 page | TC-NAV-01…04 | Met |
| L7 | Test hooks | `tests/hooks/hooks.spec.ts` | `beforeAll` (user + project via API), `beforeEach` (UI login), `afterEach` (screenshot attached), `afterAll` (account deleted) | TC-HOOK-01…02 | Met |
| L8 | Groups and tags | every file | `test.describe` (nested), `describe.configure({ mode: 'serial' })`, tags `@smoke` `@regression` `@api` `@mocked` `@visual` `@responsive` `@auth` `@e2e` `@codegen` `@cross-browser`; `npm run test:smoke` etc. | all | Met |
| L9 | Codegen | `tests/codegen/` | A real Codegen recording (23 Dec 2026): login with a wrong password, Assert text, Assert visibility, links to Forgot password and Create account. Inspector screenshot `22-codegen-inspector.png` | TC-CG-01 | Met |
| L10 | Screenshots and video | `playwright.config.ts` | `screenshot: 'on'`, `video: 'on'`, `trace: 'on-first-retry'`; `page.screenshot()` in `afterEach`; element and full-page screenshots in `tests/visual/` | all | Met |
| L11 | HTML report | `playwright.config.ts` | `reporter: [['list'], ['html']]` → `playwright-report/`; `npm run report`; uploaded by CI | all | Met |
| L12 | Page Object Model (≥ 5 pages) | `pages/` | 8 classes: `LoginPage`, `RegisterPage`, `ProjectsPage`, `ProjectFormPage`, `LocalRepositoriesPage`, `DashboardPage`, `FindingsPage`, `ProfilePage`, plus `Sidebar` component. Locators are fields, actions are methods (`login`, `register`, `upload`, `createLocalProject`, `startFullScan`, `openDetails`, `deleteProject`, `logout` …). `tests/pom/main-journey.spec.ts` uses only page objects | TC-POM-01 and most others | Met |
| L13 | Built-in and custom fixtures | `fixtures/test-fixtures.ts` | Built-in `page`, `context`, `browser`, `request`. Custom: one fixture per page object, `project` (with teardown), `scannedProject` (depends on `project`) | TC-LOC-04, TC-ACT-02…04, TC-WAIT-01…04, TC-POM-01 | Met |
| L14 | Data-driven testing | `tests/data-driven/`, `test-data/users/` | One test per row from 2 JSON files and 1 CSV file (11 tests) | TC-DDT-01…11 | Met |
| L15 | Authentication and session | `tests/setup/`, `tests/auth/` | Login once in a setup project → `storageState` reused by all browser projects; HttpOnly cookie check, shared tab, empty context, logout ends the session | TC-SET-01, TC-AUTH-01…06 | Met |
| L16 | Network interception and mocking | `tests/network-mocking/` | `page.route` + `fulfill` (fake list, empty, 500, 423), `route.fetch` (edit a real response), delayed response, `abort`, `page.on('request')` | TC-MOCK-01…07 | Met |
| L17 | API testing GET/POST/PUT/PATCH/DELETE | `tests/api/` | CodeAudit API (answered by the mock backend unless `AST_BACKEND_URL` is set): GET, POST (JSON and multipart), PUT, DELETE, 401/404/422. PATCH on `dummy-api/server.mjs` because CodeAudit has no PATCH endpoint | TC-API-01…18 | Met |
| L18 | Visual regression | `tests/visual/` + `visual.spec.ts-snapshots/` | `toHaveScreenshot` for 2 pages and 1 element, Chrome baselines, masks, animations off, fonts fixed | TC-VIS-01…03 | Met |
| L19 | Cross-browser | `playwright.config.ts` | `chromium` runs all 55 UI tests; `firefox` runs the 2 tests tagged `@cross-browser` (log in and log out, login page assertions) | TC-AST-01, TC-AUTH-06 | Met |
| L20 | Responsive design | `tests/responsive/`, config | `mobile` (Pixel 7) and `tablet` (iPad Mini) projects, `setViewportSize` loop, layout and overflow checks | TC-RES-01…07 | Met (2 tests document defect DEF-01) |
| L21 | CI/CD with GitHub Actions | `../.github/workflows/ast-tests.yml` | Installs Node.js and the browsers, runs every project without Docker, uploads report and evidence | whole suite | Workflow ready; see [RESULTS.md](../2-results/RESULTS.md) for its run status |
| L22 | Playwright and AI | `tests/ai/`, `docs/3-ai/` | Planner, Generator and Healer run through the `playwright-test` MCP server (log in `docs/3-ai/mcp-session-log.jsonl`) | TC-AI-01…04 | Met |
| L23 | Playwright MCP | `.mcp.json` | `npx playwright run-test-mcp-server`: 92 tools; 50 tool calls made by the three agents (`23-mcp-server.png`) | TC-AI-01…04 | Met |
| L24 | Planner agent | `.claude/agents/playwright-test-planner.md`, `specs/` | Explored Projects, New Project and Profile; saved `specs/codeaudit-settings.plan.md` (3 scenarios) | TC-AI-01 | Met |
| L25 | Generator agent | `.claude/agents/playwright-test-generator.md`, `tests/ai/generated/` | Ran each plan step live and wrote 3 tests to `tests/ai/generated/`; all passed on the first run | TC-AI-02…04 | Met |
| L26 | Healer agent | `.claude/agents/playwright-test-healer.md` | A generated test was broken on purpose (wrong button name); the healer ran, debugged, found `Save Changes` and the test passed again | TC-AI-02 | Met |
| L27 | Manual vs AI comparison | `docs/3-ai/AI-COMPARISON.md` | Both columns filled from the real runs, with a conclusion | — | Met |
| L28 | Documentation and reporting | `README.md`, `docs/` | Folder guide, requirement map, how to run | — | Met |
| L29 | Test case design and implementation | `docs/1-test-design/TEST-CASES.md` | Every test with ID, precondition, steps, expected result | — | Met |
| L30 | RTM | this file | Lab → code → tests, and SRS FR → tests | — | Met |
| L31 | Execution results and analysis | `docs/2-results/RESULTS.md` | Counts per project and topic, timings, analysis | — | Met |
| L32 | Defect reporting | `docs/2-results/DEFECTS.md` | DEF-01 with steps, expected, actual, evidence, cause, fix; test-script problems | TC-RES-06, TC-RES-07 | Met |
| L33 | GitHub repository and source control | branch `test-version-2` (Docker-free version of PR 112) | Commits per change | — | Met |
| L34 | Final report with screenshots | `docs/4-final-report/` | Word report with test case tables, code and screenshots, including Codegen and AI | — | Met |

## 2. CodeAudit SRS requirement → test cases

| FR | Requirement (short) | Test cases |
| --- | --- | --- |
| FR1.1–FR1.4 | Enter name, email, password, confirm password | TC-WAIT-05, TC-DDT-07…11, TC-SET-01 |
| FR1.5 | Create an account when fields are valid | TC-WAIT-05, TC-API-04 |
| FR1.6 | Link from Register to Log In | TC-CG-01 (reverse link), TC-LOC-01 |
| FR2.1–FR2.2 | Enter email and password | TC-ACT-01, TC-DDT-01…04 |
| FR2.3 | Validate credentials, start session, open Projects | TC-SET-01, TC-DDT-05…06, TC-AUTH-06, TC-HOOK-01 |
| FR2.4 | Only logged-in users see protected screens | TC-AUTH-04, TC-AUTH-05, TC-API-02 |
| FR2.5 | Link from Log In to Register | TC-LOC-01, TC-CG-01 |
| FR2.6 | Forgot password link | TC-LOC-02, TC-CG-01 |
| FR3.1 | Show the user's name and email | TC-HOOK-02, TC-API-04, TC-AI-02 |
| FR3.2 | Update name and email | TC-WAIT-03, TC-API-05 |
| FR3.5 | Log out | TC-AUTH-06 |
| FR3.6 | Delete own account | TC-HOOK afterAll |
| FR3.16 | List local repositories | TC-ACT-02, TC-POM-01 |
| FR3.17 | Upload a ZIP and name it | TC-ACT-02, TC-POM-01, TC-API-06 |
| FR3.18 | Confirm upload success | TC-ACT-02, TC-POM-01 |
| FR3.21 | Delete a local repository | TC-API-12 |
| FR4.1 | Navigation from every logged-in screen | TC-NAV-01…03, TC-ACT-03 |
| FR4.2 | List projects | TC-WAIT-01, TC-MOCK-01, TC-MOCK-02 |
| FR4.3 | Start creating a project | TC-RES-06, TC-AI-04 |
| FR4.4 | Open a project's Dashboard | TC-WAIT-02 |
| FR4.5 | Rename a project | TC-API-10 |
| FR4.6 | Delete a project after confirming | TC-POM-01, TC-API-11 |
| FR4.7, FR4.8, FR4.11 | Project name, choose local source, pick repository | TC-ACT-02, TC-POM-01 |
| FR6.3 | Open findings per severity on the Dashboard | TC-POM-01 |
| FR6.10 | Start a full scan | TC-WAIT-04, TC-POM-01 |
| FR8.1 | Findings table | TC-AST-03, TC-POM-01 |
| FR8.3 | Filter findings | TC-ACT-04 |
| FR8.5 | Select findings | TC-AST-03 |
| FR8.12 | Finding location and code snippet | TC-POM-01, TC-ACT-04 |
