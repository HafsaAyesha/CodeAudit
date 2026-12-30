# Defect log

Defects found in CodeAudit by this test suite. Evidence (screenshots, videos) is in the HTML
report of the run in [RESULTS.md](RESULTS.md). Add new defects with the next ID, and open a
GitHub issue for each one so its status is tracked in the repository.

| ID | Title | Severity | Priority | Status | Found by |
| --- | --- | --- | --- | --- | --- |
| DEF-01 | Signed-in pages are not usable on a phone: the sidebar never collapses | Medium | Medium | Open | TC-RES-06, TC-RES-07 (mobile project) |

## DEF-01: Signed-in pages are not usable on a phone

- **Environment:** CodeAudit frontend on the `main` branch, Playwright `mobile` project
  (Pixel 7, 412 × 915, Chromium). Also reproducible by hand in any browser at a width under about 500 px.
- **Steps to reproduce:**
  1. Log in on a phone-sized screen.
  2. Open the Projects page.
- **Expected:** the layout adapts: the sidebar collapses or moves out of the way, and the page
  fits the screen width so "+ New Project" and the project cards can be used.
- **Actual:** the full desktop sidebar (about 260 px) stays open and takes most of the screen.
  The content column is squeezed to a few words per line, the page is 495 px wide on a 412 px
  screen (sideways scrolling), and the "+ New Project" button is cut off at the right edge, so
  clicking it times out.
- **Evidence:** `docs/4-final-report/screenshots/17-DEF-01-projects-page-on-phone.png`, and the video in the
  HTML report, which lists both tests as "expected to fail".
- **Cause (likely):** `frontend/src/styles/index.css` has breakpoints for the sign-in pages
  (`.auth-page` at 1100 px and 880 px) but none for the signed-in layout (`.app`, `.side`).
  The tablet (iPad Mini, 768 px) and desktop sizes pass.
- **Suggested fix:** below about 700 px, start with the sidebar collapsed (the app already has a
  collapsed icon rail) or turn it into a menu button.
- **How the tests handle it:** both tests call `test.fail()` on the mobile project with the
  note "DEF-01". They still run every time; when the defect is fixed they will start passing,
  Playwright will report them as "unexpectedly passed", and the `test.fail()` lines can be removed.

## Problems found in the test scripts while building them

These were mistakes in our own tests, not in CodeAudit. They are listed because they are part
of the analysis in RESULTS.md.

| # | Problem | Fix |
| --- | --- | --- |
| T1 | Tab from Email went to the "Forgot password?" link, not to Password | Assert both focus steps (TC-ACT-01) |
| T2 | `getByText('No scans yet')` matched text on two project cards (strict mode) | Use the Dashboard heading role instead |
| T3 | Scans started through the API with three analysers gave 6 findings, the UI's default gives 2 | API helper now uses the UI default (Static Analysis only) |
| T4 | `/scans/current` returns `null` before the first scan is queued | Poll with `?.status` |
| T5 | The page showed the Projects heading before the list request was sent | Wait for the response before checking the request log |
| T6 | `browser.newContext()` in a test still loads the saved session from the config | Pass an empty `storageState` explicitly |
| T7 | Visual tests passed locally but failed in CI: the app's Google web fonts loaded differently on the CI machine (4% of pixels, 1 px height) | Block Google Fonts in the visual tests so every run uses the same built-in font; baselines remade |
| T8 | On the slower CI machine WebKit finished loading the page after the mocked 1.5 s delay, so the loading spinner was already gone | Navigate with `waitUntil: 'commit'` and delay 3 s (TC-MOCK-05, since removed to simplify the suite) |
