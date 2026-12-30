# Test execution results and analysis

## Run

- **Date:** 30 December 2026
- **Command:** `./docker-test.sh` (all projects), inside `mcr.microsoft.com/playwright:v1.66.0-noble`
- **App:** CodeAudit, `testing` branch (frontend dev server + real backend, PostgreSQL, Redis, Celery worker)
- **Workers:** 1 (tests run one after another), no retries
- **Duration:** 10.1 minutes
- **Result:** 196 tests: **193 passed, 2 failed as expected** (known defect DEF-01), **1 unexpected failure** (see Stability)
- **Evidence:** HTML report (`playwright-report/`) with a screenshot and a video for the browser tests

A second run on macOS in Google Chrome (setup, chromium, mobile, tablet, api and ai projects) had 94 tests:
92 passed and 2 failed as expected, in 4.0 minutes.

## Results by project

| Project | What it runs | Tests | Passed | Expected failures | Failed |
| --- | --- | --- | --- | --- | --- |
| setup | log in once, save session | 1 | 1 | 0 | 0 |
| chromium | all UI tests, desktop Chrome | 51 | 51 | 0 | 0 |
| firefox | all UI tests, desktop Firefox | 51 | 51 | 0 | 0 |
| webkit | all UI tests, desktop Safari engine | 51 | 51 | 0 | 0 |
| mobile | @responsive tests, Pixel 7 | 7 | 4 | 2 (DEF-01) | 1 |
| tablet | @responsive tests, iPad Mini | 7 | 7 | 0 | 0 |
| api | CodeAudit API + dummy API, no browser | 18 | 18 | 0 | 0 |
| ai | Playwright and AI tests | 10 | 10 | 0 | 0 |
| **Total** | | **196** | **193** | **2** | **1** |

## Results by lab topic

Files are in `tests/fundamentals/`, except the AI tests in `tests/playwright-and-ai/`. Counts are per browser.

| Topic | File | Tests | Result |
| --- | --- | --- | --- |
| Locators | 01-locators-css-xpath | 3 | Pass |
| Actions | 02-actions | 2 | Pass |
| Assertions | 03-assertions | 2 | Pass |
| Waiting and sync | 04-auto-waiting | 3 | Pass |
| Navigation | 05-navigation | 3 | Pass |
| Hooks | 06-test-hooks | 2 | Pass |
| Groups and tags | 07-groups-and-tags | 2 | Pass |
| Codegen | 08-codegen-recorded | 1 | Pass |
| Screenshots and video | 09-screenshots-and-video | 2 | Pass |
| HTML report | 10-html-report | 1 | Pass |
| Page objects end to end | 11-page-object-model | 1 | Pass |
| Fixtures | 12-fixtures | 3 | Pass |
| Data-driven | 13-data-driven | 11 | Pass |
| Auth and session | 14-authentication-session | 6 | Pass |
| Network mocking | 15-network-mocking | 4 | Pass |
| Visual regression | 17-visual-regression | 3 | Pass |
| Cross-browser | 18-cross-browser | 2 | Pass |
| Responsive (phone, tablet) | 19-responsive-design | 7 + 7 | 11 pass, 2 expected failures, 1 failure |
| API | 16-api-testing-codeaudit, 16-api-testing-dummy | 12 + 6 | Pass |
| Playwright and AI | all files in `playwright-and-ai/` | 10 | Pass |

## Analysis

- **Cross-browser:** every UI test passed in Chromium, Firefox and WebKit, so the sign-in
  pages, project pages, uploads, scans and findings behave the same in all three engines.
  Visual baselines are kept per browser, because each engine draws fonts slightly differently.
- **Responsive:** the sign-in pages adapt correctly at every tested size (360 px to 1920 px),
  including the 880 px layout switch. The signed-in pages work on a tablet but **not on a
  phone** (DEF-01): the sidebar never collapses, the content is squeezed and the page scrolls
  sideways. This is the only defect found.
- **Speed:** the slowest tests are the ones that run a real scan (the full journey and the
  scanned project fixture). Most other tests take 1 to 4 seconds.
- **Stability:** one test failed once, "login works at small phone size" on the phone. Its screenshot shows
  the page still waiting ("Logging in…"): the login request got no answer within 10 seconds. The
  phone and tablet tests were then repeated five times each in the same setup and all 71 results were
  as expected, so this looks like a one-off delay between Docker and the API, not a wrong test. CI retries a failed test once.
- **Problems found while building the suite** were all in our own test scripts (see the second
  table in [DEFECTS.md](DEFECTS.md)), for example a locator that matched two elements and an
  API helper that started scans with different analysers from the UI.
- **Changed after the full run:** the Codegen test was replaced by a real recording. It was
  rerun on its own in Chromium, Firefox and WebKit, and passed in all three.
