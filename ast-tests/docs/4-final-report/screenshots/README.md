# Screenshots for the final report

Files 01–19 and 21 were taken by Playwright itself (`screenshot: 'on'`) at the end of each test.
The report pages (00, R-report-*) and 20 come from the run of 23 December 2026 (90 runs, 88 passed,
2 expected failures). 22–26 are the Codegen and AI agent sessions of 23 December 2026.

| File | What it shows | Requirement |
| --- | --- | --- |
| 00-html-report-summary.png | The HTML report: 90 runs, grouped by folder, with project and tag labels | HTML report, tags, cross-browser |
| 01-locators-css-login-form.png | Login page found with CSS selectors | Locators |
| 02-actions-create-project-form.png | New project created after upload, radio and dropdown | Actions |
| 03-actions-findings-filtered.png | Findings filtered to Critical after the drawer was closed with Escape | Actions |
| 04-assertions-validation-errors.png | Field errors gone, server error shown | Assertions |
| 05-waiting-scan-completed.png | A real scan finished (expect.poll) | Auto-waiting |
| 06-navigation-not-found.png | The 404 page | Navigation |
| 07-hooks-project-from-beforeAll.png | Project created in beforeAll, user logged in by beforeEach | Hooks |
| 08-pom-journey-end.png | End of the page-object journey | POM |
| 09-data-driven-empty-form.png | One data row: empty login form errors | Data-driven |
| 10-data-driven-password-checklist.png | One data row: password checklist for "abcdefgh" | Data-driven |
| 11-auth-after-logout.png | Back on Log In after logging out | Auth and session |
| 12-mocking-fake-projects.png | Projects page with mocked data | Network mocking |
| 13-mocking-server-error.png | Mocked 500 error shown to the user | Network mocking |
| 14-mocking-locked-account.png | Mocked "account locked" answer on login | Network mocking |
| 15-responsive-login-phone.png | Login page on a Pixel 7 | Responsive |
| 16-responsive-login-tablet.png | Login page on an iPad Mini | Responsive |
| 17-DEF-01-projects-page-on-phone.png | Defect DEF-01: squeezed Projects page on a phone | Defects |
| 18-responsive-projects-tablet.png | Projects page on a tablet (works) | Responsive |
| 19-codegen-test-end.png | End of the Codegen test | Codegen |
| 20-cross-browser-logout-firefox.png | Log in / log out test finished in Firefox | Cross-browser |
| 21-visual-baseline-login-chromium.png | A visual regression baseline image | Visual regression |

| 22-codegen-inspector.png | Real Codegen session: browser and Inspector with the recorded code | Codegen |
| 23-mcp-server.png | The playwright-test MCP server and its tools | MCP |
| 24-ai-planner.png | Planner agent tool calls and the saved plan | Planner |
| 25-ai-generator.png | Generator agent running steps and writing a test | Generator |
| 26-ai-healer.png | Healer agent fixing a broken test | Healer |
| R-report-*.png | HTML report filtered by topic (API, data-driven, hooks, @smoke, fixtures, @cross-browser, AI tests) and one test's detail page | HTML report |

| 27-github-actions-run.png | Last GitHub Actions run of the Playwright workflow, drawn from the GitHub API (private repo) | CI/CD |
| 28-github-pull-request.png | PR 112 commits and checks, drawn from the GitHub API | GitHub |

Every test's video is in the HTML report.
