# Test execution results and analysis

## Run

- **Date:** 21 December 2026
- **Command:** `npx playwright test` (all projects), inside `mcr.microsoft.com/playwright:v1.66.0-noble`
- **App:** CodeAudit `main` branch (frontend dev server + real backend, PostgreSQL, Redis, Celery worker)
- **Workers:** 1 (tests run one after another)
- **Duration:** 4.7 minutes (latest run, after the tests were sorted into folders)
- **Result:** 190 tests: **188 passed, 2 failed as expected** (known defect DEF-01), 0 unexpected failures, 0 flaky
- **Evidence:** HTML report (`playwright-report/`) with a screenshot and a video for every test (168 videos)

## Results by project

| Project | What it runs | Tests | Passed | Expected failures | Failed |
| --- | --- | --- | --- | --- | --- |
| setup | log in once, save session | 1 | 1 | 0 | 0 |
| chromium | all UI tests, desktop Chrome | 52 | 52 | 0 | 0 |
| firefox | all UI tests, desktop Firefox | 52 | 52 | 0 | 0 |
| webkit | all UI tests, desktop Safari engine | 52 | 52 | 0 | 0 |
| mobile | @responsive tests, Pixel 7 | 7 | 5 | 2 (DEF-01) | 0 |
| tablet | @responsive tests, iPad Mini | 7 | 7 | 0 | 0 |
| api | CodeAudit API + dummy API, no browser | 19 | 19 | 0 | 0 |
| **Total** | | **190** | **188** | **2** | **0** |

## Results by lab topic (per browser)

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
| Codegen | codegen/ | 1 | Pass |
| Seed (AI agents) | ai/ | 1 | Pass |
| Responsive (phone, tablet) | responsive/ | 7 + 7 | 12 pass, 2 expected failures |
| API | api/ | 12 + 7 | Pass |

## Analysis

- **Cross-browser:** every UI test passed in Chromium, Firefox and WebKit, so the sign-in
  pages, project pages, uploads, scans and findings behave the same in all three engines.
  Visual baselines are kept per browser, because each engine draws fonts slightly differently.
- **Responsive:** the sign-in pages adapt correctly at every tested size (360 px to 1920 px),
  including the 880 px layout switch. The signed-in pages work on a tablet but **not on a
  phone** (DEF-01): the sidebar never collapses, the content is squeezed and the page scrolls
  sideways. This is the only defect found.
- **Speed:** the slowest tests are the ones that run a real scan (the full journey and the
  expect.poll test, 6 to 9 seconds each); everything else takes about 0.5 to 2 seconds. A scan
  of the sample repository completes in a few seconds in every browser.
- **Stability:** three complete local runs and the CI run (after two test fixes, see DEFECTS.md T7 and T8) had no flaky tests. Stability comes from
  web-first assertions (no fixed sleeps), a fresh user or project for tests that change data,
  mocked data on the visual tests, and waiting on the real API (waitForResponse, expect.poll)
  where the page depends on background work.
- **Problems found while building the suite** were all in our own test scripts (see the second
  table in [DEFECTS.md](DEFECTS.md)), for example a locator that matched two elements and an
  API helper that started scans with different analysers from the UI.
- **Not yet run:** the AI agents (planner, generator, healer) and the Codegen recording need a
  person at the keyboard; their steps are in [AI-AGENTS.md](../3-ai/AI-AGENTS.md) and `../../tests/codegen/README.md`.
