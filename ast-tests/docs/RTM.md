# Requirements Traceability Matrix (RTM)

Two views: the AST lab requirements, and CodeAudit's own SRS functional requirements (FR).
Test case IDs are defined in [TEST-CASES.md](TEST-CASES.md). Status comes from the run in
[RESULTS.md](RESULTS.md).

## 1. Lab requirement → implementation → test cases

| # | Lab requirement | Implementation | Test cases | Status |
| --- | --- | --- | --- | --- |
| L1 | Fundamental Playwright testing | `playwright.config.ts`, `tests/` | all | Pass |
| L2 | Locators (CSS, XPath) | `01-locators.spec.ts`, `pages/*` | TC-LOC-01…04 | Pass |
| L3 | Actions | `02-actions.spec.ts` | TC-ACT-01…04 | Pass |
| L4 | Assertions | `03-assertions.spec.ts` | TC-AST-01…03 | Pass |
| L5 | Auto-waiting, waitForResponse, waitForURL | `04-waiting.spec.ts` | TC-WAIT-01…05 | Pass |
| L6 | Navigation | `05-navigation.spec.ts` | TC-NAV-01…04 | Pass |
| L7 | Test hooks | `06-hooks.spec.ts` | TC-HOOK-01…02 | Pass |
| L8 | Groups and tags | `test.describe` + tags in every file | all | Pass |
| L9 | Codegen | `13-codegen-recorded.spec.ts`, `codegen/README.md` | TC-CG-01 | Pass (re-record for evidence) |
| L10 | Screenshots and video | `use.screenshot/video: 'on'`, `afterEach` attachment | all | Pass |
| L11 | HTML report | `reporter: html` | all | Pass |
| L12 | Page Object Model (≥ 5 pages) | `pages/` (8 classes) | TC-POM-01 and most others | Pass |
| L13 | Built-in and custom fixtures | `fixtures/test-fixtures.ts` | TC-LOC-04, TC-ACT-04, TC-WAIT-01…04, TC-POM-01 | Pass |
| L14 | Data-driven testing | `08-data-driven.spec.ts`, `test-data/` | TC-DDT-01…11 | Pass |
| L15 | Authentication and session | `auth.setup.ts`, `09-auth-session.spec.ts` | TC-SET-01, TC-AUTH-01…06 | Pass |
| L16 | Network interception and mocking | `10-network-mocking.spec.ts` | TC-MOCK-01…07 | Pass |
| L17 | API testing GET/POST/PUT/PATCH/DELETE | `api-codeaudit.spec.ts`, `api-dummy.spec.ts` | TC-API-01…19 | Pass |
| L18 | Visual regression | `11-visual.spec.ts` + baselines | TC-VIS-01…03 | Pass |
| L19 | Cross-browser | chromium, firefox, webkit projects | all UI cases × 3 | Pass |
| L20 | Responsive design | mobile, tablet projects; `12-responsive.spec.ts` | TC-RES-01…07 | Pass, 2 expected failures (DEF-01) |
| L21 | CI/CD with GitHub Actions | `.github/workflows/ast-tests.yml` | whole suite | See RESULTS.md |
| L22 | Playwright and AI | `docs/AI-AGENTS.md` | L23–L26 | To be run by the team |
| L23 | Playwright MCP | `.mcp.json` | — | To be run by the team |
| L24 | Planner agent | `.claude/agents/playwright-test-planner.md`, `specs/` | — | To be run by the team |
| L25 | Generator agent | `.claude/agents/playwright-test-generator.md`, `tests/ai-generated/` | — | To be run by the team |
| L26 | Healer agent | `.claude/agents/playwright-test-healer.md` | — | To be run by the team |
| L27 | Manual vs AI comparison | `docs/AI-COMPARISON.md` | — | Fill in after L24–L26 |
| L28 | Documentation and reporting | `README.md`, `docs/` | — | Done |
| L29 | Test case design | `docs/TEST-CASES.md` | — | Done |
| L30 | RTM | this file | — | Done |
| L31 | Execution results and analysis | `docs/RESULTS.md` | — | Done |
| L32 | Defect reporting | `docs/DEFECTS.md` | TC-RES-06, TC-RES-07 | Done |
| L33 | GitHub repository and source control | branch + pull request | — | Done |
| L34 | Final report with screenshots | `docs/REPORT-OUTLINE.md` | — | Outline ready |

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
| FR3.1 | Show the user's name and email | TC-HOOK-02, TC-API-04 |
| FR3.2 | Update name and email | TC-WAIT-03, TC-API-05 |
| FR3.5 | Log out | TC-AUTH-06 |
| FR3.6 | Delete own account | TC-HOOK afterAll |
| FR3.16 | List local repositories | TC-ACT-02, TC-POM-01 |
| FR3.17 | Upload a ZIP and name it | TC-ACT-02, TC-POM-01, TC-API-06 |
| FR3.18 | Confirm upload success | TC-ACT-02, TC-POM-01 |
| FR3.21 | Delete a local repository | TC-API-12 |
| FR4.1 | Navigation from every logged-in screen | TC-NAV-01…03, TC-ACT-03 |
| FR4.2 | List projects | TC-WAIT-01, TC-MOCK-01, TC-MOCK-02 |
| FR4.3 | Start creating a project | TC-RES-06 |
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
