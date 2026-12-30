# Requirements Traceability Matrix (RTM)

Two views: the AST lab requirements, and CodeAudit's own SRS functional requirements (FR).
Test case IDs are defined in [TEST-CASES.md](TEST-CASES.md). Status comes from the run in
[RESULTS.md](../2-results/RESULTS.md).

## 1. Lab requirement → implementation → test cases

Checked against the code on 30 December 2026. **Met** = the code does it and the tests pass.
**Needs you** = everything is set up, but the lab wants evidence of a person running a tool.

| # | Lab requirement | Folder / file | What the code shows | Test cases | Verdict |
| --- | --- | --- | --- | --- | --- |
| L1 | Fundamental Playwright testing | `playwright.config.ts`, `tests/` | `@playwright/test` runner, config, 196 tests in 28 files | all | Met |
| L2 | Locators (CSS and XPath) | `tests/fundamentals/01-locators-css-xpath.spec.ts`, `pages/` | CSS: tag.class, attribute, descendant, class lists. XPath: `text()`, `@attr`, `contains()`, `normalize-space()`, `following-sibling` axis. Also role/label/text, `filter`, `first`. XPath in `ProjectsPage.card()` and `RegisterPage.fieldError()` | TC-LOC-01…03 | Met |
| L3 | Actions | `tests/fundamentals/02-actions.spec.ts` | `fill`, `clear`, `pressSequentially`, `press`, `keyboard.type`, `click`, `hover`, `check`, `selectOption`, `setInputFiles` | TC-ACT-01…02 | Met |
| L4 | Assertions (toBeVisible, toBeHidden …) | `tests/fundamentals/03-assertions.spec.ts` (and every file) | 27 kinds, incl. `toBeVisible` (58 uses), `toBeHidden` (5), `toHaveText`, `toHaveURL`, `toHaveTitle`, `toHaveValue`, `toHaveAttribute`, `toHaveClass`, `toBeChecked`, `toBeEnabled`, `toBeFocused`, `toBeEmpty`, `toBeInViewport`, `not.` | TC-AST-01…02 | Met |
| L5 | Auto-waiting and synchronization | `tests/fundamentals/04-auto-waiting.spec.ts` | auto-waiting assertions, `waitForResponse`, `waitForURL`; `expect.poll` in `helpers/api.ts`; no fixed sleeps | TC-WAIT-01, 02, 06 | Met |
| L6 | Navigation | `tests/fundamentals/05-navigation.spec.ts` | `goto`, link clicks, `goBack`, `goForward`, `reload`, redirects, 404 page | TC-NAV-01, 03, 04 | Met |
| L7 | Test hooks | `tests/fundamentals/06-test-hooks.spec.ts` | `beforeAll` (user via API), `beforeEach` (UI login), `afterEach` (screenshot attached), `afterAll` (account deleted) | TC-HOOK-01…02 | Met |
| L8 | Groups and tags | every file, `tests/fundamentals/07-groups-and-tags.spec.ts` | `test.describe` (nested), `describe.configure({ mode: 'serial' })`, tags `@smoke` `@regression` `@api` `@mocked` `@visual` `@responsive` `@auth` `@e2e` `@codegen`; `npm run test:smoke` etc. | TC-TAG-01…02, all | Met |
| L9 | Codegen | `tests/fundamentals/08-codegen-recorded.spec.ts` | `npm run codegen`; a test in Codegen's output style; recording steps in `tests/fundamentals/08-codegen-how-to-record.md` | TC-CG-01 | **Needs you**: record your own session and keep Inspector screenshots |
| L10 | Screenshots and video | `playwright.config.ts`, `tests/fundamentals/09-screenshots-and-video.spec.ts` | `screenshot: 'on'`, `video: 'on'`, `trace: 'on-first-retry'`; `page.screenshot()` in `afterEach`; element and full-page screenshots in `tests/fundamentals/17-visual-regression.spec.ts` | TC-EVID-01…02, all | Met |
| L11 | HTML report | `playwright.config.ts`, `tests/fundamentals/10-html-report.spec.ts` | `reporter: [['list'], ['html']]` → `playwright-report/`; `npm run report`; uploaded by CI | TC-REP-01, all | Met |
| L12 | Page Object Model (≥ 5 pages) | `pages/`, `tests/fundamentals/11-page-object-model.spec.ts` | 8 classes: `LoginPage`, `RegisterPage`, `ProjectsPage`, `ProjectFormPage`, `LocalRepositoriesPage`, `DashboardPage`, `FindingsPage`, `ProfilePage`, plus `Sidebar` component. Locators are fields, actions are methods (`login`, `register`, `upload`, `createLocalProject`, `startFullScan`, `openDetails`, `deleteProject`, `logout` …). `tests/fundamentals/11-page-object-model.spec.ts` uses only page objects | TC-POM-01 and most others | Met |
| L13 | Built-in and custom fixtures | `fixtures/test-fixtures.ts`, `tests/fundamentals/12-fixtures.spec.ts` | Built-in `page`, `context`, `browser`, `request`. Custom: one fixture per page object, `project` (with teardown), `scannedProject` (depends on `project`) | TC-FIX-01…03 | Met |
| L14 | Data-driven testing | `tests/fundamentals/13-data-driven.spec.ts`, `test-data/users/` | One test per row from 2 JSON files and 1 CSV file (11 tests) | TC-DDT-01…11 | Met |
| L15 | Authentication and session | `tests/fundamentals/00-login-once.setup.ts`, `tests/fundamentals/14-authentication-session.spec.ts` | Login once in a setup project → `storageState` reused by all browser projects; HttpOnly cookie check, shared tab, empty context, logout ends the session | TC-SET-01, TC-AUTH-01…06 | Met |
| L16 | Network interception and mocking | `tests/fundamentals/15-network-mocking.spec.ts` | `page.route` + `fulfill` (fake list, empty, 500, 423) | TC-MOCK-01…03, 07 | Met |
| L17 | API testing GET/POST/PUT/PATCH/DELETE | `tests/fundamentals/16-api-testing-*.spec.ts` | CodeAudit API: GET, POST (JSON and multipart), PUT, DELETE, 401/404/422. PATCH on `dummy-api/server.mjs` because CodeAudit has no PATCH endpoint | TC-API-01…18 | Met |
| L18 | Visual regression | `tests/fundamentals/17-visual-regression.spec.ts` + `17-visual-regression.spec.ts-snapshots/` | `toHaveScreenshot` for 2 pages and 1 element, per browser baselines, masks, animations off, fonts fixed | TC-VIS-01…03 | Met |
| L19 | Cross-browser | `playwright.config.ts`, `tests/fundamentals/18-cross-browser.spec.ts` | `chromium`, `firefox`, `webkit` projects; 51 UI tests each | TC-XB-01…02, all UI cases | Met |
| L20 | Responsive design | `tests/fundamentals/19-responsive-design.spec.ts`, config | `mobile` (Pixel 7) and `tablet` (iPad Mini) projects, `setViewportSize` loop, layout and overflow checks | TC-RES-01…07 | Met (2 tests document defect DEF-01) |
| L21 | CI/CD with GitHub Actions | `../.github/workflows/ast-tests.yml` | Starts the Docker stack, runs every project in Playwright's image, uploads report and evidence; green on PR 112 | whole suite | Met |
| L22 | Playwright and AI | `tests/playwright-and-ai/` | One folder, one number per topic; runs as the `ai` project without the backend | TC-AI-01…10 | Met |
| L23 | Playwright MCP | `.mcp.json`, `tests/playwright-and-ai/01-playwright-mcp.md` | Two servers configured; a recorded browser session | — | Met; **add your own screenshots** |
| L24 | Planner agent | `tests/playwright-and-ai/02-planner-agent-test-plan.md` | Plan with 4 scenarios, saved by the `planner_save_plan` tool | TC-AI-01 | Met; **add your own screenshots** |
| L25 | Generator agent | `tests/playwright-and-ai/03-generator-agent-*.spec.ts` | 4 tests, written by the `generator_write_test` tool | TC-AI-02…05 | Met; **add your own screenshots** |
| L26 | Healer agent | `tests/playwright-and-ai/04-healer-agent-healed.spec.ts`, `04-healer-agent-report.md` | Broken locator found and fixed; before and after recorded | TC-AI-06 | Met; **add your own screenshots** |
| L27 | Manual vs AI comparison | `tests/playwright-and-ai/05-comparison-manual-vs-ai.md`, `05-comparison-manual.spec.ts` | Same 4 scenarios both ways, measured over 5 runs | TC-AI-07…10 | **Needs you**: rewrite the manual tests yourself and add your time |
| L28 | Documentation and reporting | `README.md`, `docs/` | Folder guide, requirement map, how to run | — | Met |
| L29 | Test case design and implementation | `docs/1-test-design/TEST-CASES.md` | Every test with ID, precondition, steps, expected result | — | Met |
| L30 | RTM | this file | Lab → code → tests, and SRS FR → tests | — | Met |
| L31 | Execution results and analysis | `docs/2-results/RESULTS.md` | Counts per project and topic, timings, analysis | — | Met |
| L32 | Defect reporting | `docs/2-results/DEFECTS.md` | DEF-01 with steps, expected, actual, evidence, cause, fix; test-script problems | TC-RES-06, TC-RES-07 | Met |
| L33 | GitHub repository and source control | branch `claude/project-thread-5zsuiw`, PR 112 | Commits per change, CI on the PR | — | Met |
| L34 | Final report with screenshots | `docs/4-final-report/` | Outline and a `screenshots/` folder of test evidence | — | **Needs you**: write the report (add Codegen and AI screenshots) |

## 2. CodeAudit SRS requirement → test cases

| FR | Requirement (short) | Test cases |
| --- | --- | --- |
| FR1.1–FR1.4 | Enter name, email, password, confirm password | TC-DDT-07…11, TC-SET-01 |
| FR1.5 | Create an account when fields are valid | TC-API-04 |
| FR1.6 | Link from Register to Log In | TC-CG-01 (reverse link), TC-LOC-01 |
| FR2.1–FR2.2 | Enter email and password | TC-ACT-01, TC-DDT-01…04 |
| FR2.3 | Validate credentials, start session, open Projects | TC-SET-01, TC-DDT-05…06, TC-AUTH-06, TC-HOOK-01 |
| FR2.4 | Only logged-in users see protected screens | TC-AUTH-04, TC-AUTH-05, TC-API-02 |
| FR2.5 | Link from Log In to Register | TC-LOC-01, TC-CG-01 |
| FR2.6 | Forgot password link | TC-LOC-02, TC-CG-01 |
| FR3.1 | Show the user's name and email | TC-HOOK-02, TC-API-04 |
| FR3.2 | Update name and email | TC-API-05 |
| FR3.5 | Log out | TC-AUTH-06 |
| FR3.6 | Delete own account | TC-HOOK afterAll |
| FR3.16 | List local repositories | TC-ACT-02, TC-POM-01 |
| FR3.17 | Upload a ZIP and name it | TC-ACT-02, TC-POM-01, TC-API-06 |
| FR3.18 | Confirm upload success | TC-ACT-02, TC-POM-01 |
| FR3.21 | Delete a local repository | TC-API-12 |
| FR4.1 | Navigation from every logged-in screen | TC-NAV-01, TC-NAV-03 |
| FR4.2 | List projects | TC-WAIT-01, TC-MOCK-01, TC-MOCK-02 |
| FR4.3 | Start creating a project | TC-RES-06 |
| FR4.4 | Open a project's Dashboard | TC-WAIT-02 |
| FR4.5 | Rename a project | TC-API-10 |
| FR4.6 | Delete a project after confirming | TC-POM-01, TC-API-11 |
| FR4.7, FR4.8, FR4.11 | Project name, choose local source, pick repository | TC-ACT-02, TC-POM-01 |
| FR6.3 | Open findings per severity on the Dashboard | TC-POM-01 |
| FR6.10 | Start a full scan | TC-POM-01 |
| FR8.1 | Findings table | TC-POM-01, TC-FIX-03 |
| FR8.3 | Filter findings | Not covered |
| FR8.5 | Select findings | Not covered |
| FR8.12 | Finding location and code snippet | TC-POM-01 |
