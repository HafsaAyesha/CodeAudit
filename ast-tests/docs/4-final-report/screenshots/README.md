# Screenshots for the final report

Taken by Playwright itself (`screenshot: 'on'`) during the full run of 21 December 2026
(190 tests, 188 passed, 2 expected failures). Each is the page at the end of that test.
Images 22 and 23 were taken on 30 December 2026 while recording with Codegen.

| File | What it shows | Requirement |
| --- | --- | --- |
| 00-html-report-summary.png | The HTML report: 190 passed, grouped by folder, with browser and tag labels | HTML report, tags, cross-browser |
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
| 19-codegen-test-end.png | End of the earlier Codegen-style test, before the real recording | Codegen |
| 20-cross-browser-projects-chromium/firefox/webkit.png | Same mocked page in the three browsers | Cross-browser, visual |
| 21-visual-baseline-login-chromium.png | A visual regression baseline image | Visual regression |
| 22-codegen-inspector.png | The Playwright Inspector with the recorded test | Codegen |
| 23-codegen-assert-text.png | Adding an "Assert text" check while recording | Codegen |

Still to add yourself: the GitHub Actions run, and the MCP and
AI agent screenshots (see `../../../tests/playwright-and-ai/README.md`). Every test's video is in the HTML report.
