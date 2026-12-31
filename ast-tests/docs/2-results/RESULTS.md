# Test execution results and analysis

## Docker-free run on branch `test-version-2` (31 December 2026)

- **Command:** `npx playwright test` with the mock backend; no Docker, Python, PostgreSQL or Redis available to it
- **Machine:** Ubuntu 24.04, Node.js 22, Playwright 1.66.0 with an already installed, older Chromium
- **Duration:** 1.3 minutes, 1 worker

| Project | Tests | Passed | Expected failures | Not run |
| --- | --- | --- | --- | --- |
| setup | 1 | 1 | 0 | 0 |
| chromium | 55 | 55 | 0 | 0 |
| firefox | 2 | 0 | 0 | 2 (Firefox could not be installed on this machine) |
| mobile | 7 | 5 | 2 (DEF-01) | 0 |
| tablet | 7 | 7 | 0 | 0 |
| api | 18 | 18 | 0 | 0 |
| **Total** | **90** | **86** | **2** | **2** |

- **Same result on the real backend:** the same tests were run on the same day against the real
  API, worker, PostgreSQL and Redis (started without Docker), with the same result for every test.
- **Visual tests:** compared with images taken on the same machine from the real backend, because
  the committed images were made with a newer Chromium. They were not compared with the committed ones.
- **First GitHub Actions run (31 December 2026):** 87 passed (2 of them the expected DEF-01 failures,
  and both Firefox tests), 3 failed: TC-VIS-01 to TC-VIS-03. That run used the plain GitHub machine,
  whose fonts differ from the Playwright image the baselines were made in, so 2% to 5% of the pixels
  differed. The workflow now runs inside that image.
- **Not tested:** Windows and macOS.
- **What it proves:** the frontend works. See "The mock backend" in [README.md](../../README.md).

The rest of this file is the earlier full run in Docker, the one in the lab report.

## Run

- **Date:** 23 December 2026
- **Command:** `npx playwright test` (all projects), inside `mcr.microsoft.com/playwright:v1.66.0-noble`
- **App:** CodeAudit `main` branch (frontend dev server + real backend, PostgreSQL, Redis, Celery worker)
- **Workers:** 1 (tests run one after another)
- **Duration:** 1.9 minutes
- **Result:** 90 test runs (81 different tests): **88 passed, 2 failed as expected** (known defect DEF-01), 0 unexpected failures, 0 flaky
- **Evidence:** HTML report (`playwright-report/`) with a screenshot and a video for every browser test

The suite was slimmed on 23 December 2026: every UI test runs in Chrome only, 2 tests also run
in Firefox for the cross-browser requirement, and the repeated dummy-API lifecycle test was removed.

## Results by project

| Project | What it runs | Tests | Passed | Expected failures | Failed |
| --- | --- | --- | --- | --- | --- |
| setup | log in once, save session | 1 | 1 | 0 | 0 |
| chromium | all UI tests, desktop Chrome | 55 | 55 | 0 | 0 |
| firefox | @cross-browser tests, desktop Firefox | 2 | 2 | 0 | 0 |
| mobile | @responsive tests, Pixel 7 | 7 | 5 | 2 (DEF-01) | 0 |
| tablet | @responsive tests, iPad Mini (Chromium) | 7 | 7 | 0 | 0 |
| api | CodeAudit API + dummy API, no browser | 18 | 18 | 0 | 0 |
| **Total** | | **90** | **88** | **2** | **0** |

## Results by lab topic

| Topic | File | Tests | Result |
| --- | --- | --- | --- |
| Locators | fundamentals/01-locators | 4 | Pass |
| Actions | fundamentals/02-actions | 4 | Pass |
| Assertions | fundamentals/03-assertions | 3 | Pass |
| Waiting and sync | fundamentals/04-waiting | 5 | Pass |
| Navigation | fundamentals/05-navigation | 4 | Pass |
| Hooks | hooks/ | 2 | Pass |
| POM end to end | pom/ | 1 | Pass |
| Data-driven | data-driven/ | 11 | Pass |
| Auth and session | auth/ | 6 | Pass |
| Network mocking | network-mocking/ | 7 | Pass |
| Visual regression | visual/ | 3 | Pass |
| Codegen (real recording) | codegen/ | 1 | Pass |
| AI: seed + 3 generated tests | ai/ | 4 | Pass |
| Cross-browser (Firefox) | auth/, fundamentals/03 | 2 | Pass |
| Responsive (phone, tablet) | responsive/ | 7 + 7 | 12 pass, 2 expected failures |
| API | api/ | 12 + 6 | Pass |

## Analysis

- **Cross-browser:** the login page checks and the log in / log out journey pass in both Chrome
  and Firefox, so sign-in works the same in both engines.
- **Responsive:** the sign-in pages adapt correctly at every tested size (360 px to 1920 px),
  including the 880 px layout switch. The signed-in pages work on a tablet but **not on a
  phone** (DEF-01): the sidebar never collapses, the content is squeezed and the page scrolls
  sideways. This is the only defect found.
- **Speed:** the slowest tests run a real scan (the full journey and the expect.poll test, 6 to
  9 seconds each); everything else takes about 0.5 to 2 seconds.
- **Stability:** no flaky tests in the full runs and in CI. Stability comes from web-first
  assertions (no fixed sleeps), a fresh user or project for tests that change data, mocked data
  on the visual tests, and waiting on the real API (waitForResponse, expect.poll).
- **AI tests:** the 3 generated tests passed on the first run and in 5 repeated runs.
- **Problems found while building the suite** were all in our own test scripts (see the second
  table in [DEFECTS.md](DEFECTS.md)).
