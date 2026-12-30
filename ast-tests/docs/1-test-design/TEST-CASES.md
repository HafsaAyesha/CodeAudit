# Test case design

Each test case below is one Playwright test (data-driven cases are one row per data set).
**Pre** = precondition. "Signed in" means the session saved by `tests/fundamentals/00-login-once.setup.ts`.
"Project" and "scanned project" are the custom fixtures in `fixtures/test-fixtures.ts`.

## TC-SET: setup

| ID | Test | Pre | Steps | Expected result |
| --- | --- | --- | --- | --- |
| TC-SET-01 | log in once and save the session | Backend up | Register + verify a new user through the API, log in through the UI, save storageState | Projects page shows the user's name; `.auth/user.json` written |

## TC-LOC: locators (`tests/fundamentals/01-locators-css-xpath.spec.ts`, @smoke)

| ID | Test | Pre | Steps | Expected result |
| --- | --- | --- | --- | --- |
| TC-LOC-01 | CSS selectors find the login form | Signed out | Open /login; locate by tag.class, attribute, descendant and class | Heading, inputs, button, link found; 2 `.field` elements |
| TC-LOC-02 | XPath finds the same elements | Signed out | Locate by text(), @attribute, normalize-space(), contains(), following-sibling axis | All found; password input has type=password |
| TC-LOC-03 | built-in locators | Signed out | getByRole, getByLabel, getByText | Heading visible, email editable, button visible |

## TC-ACT: actions (`tests/fundamentals/02-actions.spec.ts`, @regression)

| ID | Test | Pre | Steps | Expected result |
| --- | --- | --- | --- | --- |
| TC-ACT-01 | fill, clear, type, press keys | Signed out | fill, clear, pressSequentially, Tab twice, keyboard.type, Enter | Focus moves link → password; "Invalid email or password." |
| TC-ACT-02 | click, hover, radio, select, upload | Signed in | Upload ZIP (setInputFiles), hover link, fill name, check Local radio, selectOption repository, click Create | Upload confirmed; project page opens |

## TC-AST: assertions (`tests/fundamentals/03-assertions.spec.ts`, @regression)

| ID | Test | Pre | Steps | Expected result |
| --- | --- | --- | --- | --- |
| TC-AST-01 | page, text, value, state and attribute assertions | Signed out | Open /login, fill email | toHaveTitle, toHaveURL, toBeVisible, toHaveText, toContainText, toBeEmpty, toHaveAttribute, toBeEnabled, toHaveClass, toBeHidden, toHaveCount, toHaveValue, not.toBeEmpty all pass |
| TC-AST-02 | validation errors appear and disappear | Signed out | Submit empty form, then wrong credentials | Field errors visible, aria-invalid=true; then errors hidden and server error shown |

## TC-WAIT: auto-waiting and synchronization (`tests/fundamentals/04-auto-waiting.spec.ts`, @regression)

| ID | Test | Pre | Steps | Expected result |
| --- | --- | --- | --- | --- |
| TC-WAIT-01 | waitForResponse | Signed in | Wait for GET /api/projects while opening /projects | Status 200 |
| TC-WAIT-02 | waitForURL after Open | Project | Click Open on the card | URL is /projects/:id; "No scans yet" shown |
| TC-WAIT-06 | auto-waiting | Project | Open /projects, no manual wait | The project link becomes visible |

## TC-NAV: navigation (`tests/fundamentals/05-navigation.spec.ts`, @smoke)

| ID | Test | Pre | Steps | Expected result |
| --- | --- | --- | --- | --- |
| TC-NAV-01 | goto, back, forward, reload | Signed in | /projects → Settings link → back → forward → reload | URLs match each step; still signed in after reload |
| TC-NAV-03 | inside a project | Project | Click Findings, Scans, Settings, Dashboard | URL changes each time |
| TC-NAV-04 | redirects and 404 | Signed in | Open / and an unknown path | / → /projects; "Page not found" |

## TC-HOOK: hooks (`tests/fundamentals/06-test-hooks.spec.ts`, @regression)

| ID | Test | Pre | Steps | Expected result |
| --- | --- | --- | --- | --- |
| TC-HOOK-01 | the new user has no projects yet | beforeAll made the user; beforeEach logged in | Look at Projects | Empty state is visible |
| TC-HOOK-02 | user from beforeAll in sidebar | same | Look at sidebar | Name and email shown; afterEach attaches a screenshot; afterAll deletes the account |

## TC-POM: page objects end to end (`tests/fundamentals/11-page-object-model.spec.ts`, @regression @e2e)

| ID | Test | Pre | Steps | Expected result |
| --- | --- | --- | --- | --- |
| TC-POM-01 | upload → project → scan → finding → delete | Signed in | Only page-object methods: upload ZIP, create project, start full scan, dashboard, findings, details, delete | 1 critical + 1 low open; 2 findings; drawer shows `return eval(x)`; project removed |

## TC-DDT: data-driven (`tests/fundamentals/13-data-driven.spec.ts`, @regression)

| ID | Test | Data | Expected result |
| --- | --- | --- | --- |
| TC-DDT-01…04 | login form rejects bad input | `invalid-logins.json` (4 rows) | The right field error(s); stays on /login |
| TC-DDT-05…06 | server refuses wrong credentials | `wrong-credentials.json` (2 rows) | "Invalid email or password." |
| TC-DDT-07…11 | password checklist | `password-rules.csv` (5 rows) | Each rule shown as met / not met as in the CSV |

## TC-AUTH: authentication and session (`tests/fundamentals/14-authentication-session.spec.ts`, @smoke @auth)

| ID | Test | Pre | Expected result |
| --- | --- | --- | --- |
| TC-AUTH-01 | saved session opens Projects | storageState | Projects visible; GET /api/me is 200 |
| TC-AUTH-02 | session cookie is HttpOnly | storageState | Every cookie httpOnly; `document.cookie` empty |
| TC-AUTH-03 | second tab shares the session | storageState | Profile opens in a new tab |
| TC-AUTH-04 | new context has no session | none | Redirect to /login |
| TC-AUTH-05 | protected pages redirect | Signed out | 3 paths → /login; /api/me 401 |
| TC-AUTH-06 | log out ends the session | Own new user | /api/me 200 → logout → 401; /projects → /login |

## TC-MOCK: network interception and mocking (`tests/fundamentals/15-network-mocking.spec.ts`, @mocked)

| ID | Test | Route | Expected result |
| --- | --- | --- | --- |
| TC-MOCK-01 | fake projects list | fulfill `mock-projects.json` | 2 mocked cards |
| TC-MOCK-02 | empty list | fulfill `[]` | Empty state |
| TC-MOCK-03 | server error | fulfill 500 | Error alert with the message |
| TC-MOCK-07 | locked account | fulfill 423 on login | "Too many failed attempts." and reset link |

## TC-API: API tests (`tests/fundamentals/16-api-testing-codeaudit.spec.ts`, `tests/fundamentals/16-api-testing-dummy.spec.ts`, @api)

| ID | Method and endpoint | Expected result |
| --- | --- | --- |
| TC-API-01 | GET /api/health/ready | 200 `{status: ok, database: ok}` |
| TC-API-02 | GET /api/me without session | 401 |
| TC-API-03 | POST /api/auth/register weak password | 422 |
| TC-API-04 | POST register, verify, login; GET /api/me | 200; email and name match |
| TC-API-05 | PUT /api/me | 200; new name |
| TC-API-06 | POST /api/local-repositories (multipart) | id returned |
| TC-API-07 | POST /api/projects | 201; fields match |
| TC-API-08 | POST /api/projects duplicate name | Not OK |
| TC-API-09 | GET /api/projects and /api/projects/:id | Listed; name matches |
| TC-API-10 | PUT /api/projects/:id | 200; renamed |
| TC-API-11 | DELETE /api/projects/:id | 204; then GET 404 |
| TC-API-12 | DELETE /api/local-repositories/:id | 204; list empty |
| TC-API-13 | GET /api/notes | 200; the one note is listed |
| TC-API-14 | GET /api/notes/:id and unknown id | 200 note; 404 |
| TC-API-15 | POST /api/notes | 201 with defaults; 422 without title |
| TC-API-16 | PUT /api/notes/:id | 200; whole note replaced |
| TC-API-17 | PATCH /api/notes/:id | 200; only sent fields change |
| TC-API-18 | DELETE /api/notes/:id | 204; then 404 |

## TC-VIS: visual regression (`tests/fundamentals/17-visual-regression.spec.ts`, @visual)

| ID | Test | Expected result |
| --- | --- | --- |
| TC-VIS-01 | login page | Matches `login-page-<browser>-linux.png` |
| TC-VIS-02 | login form with errors (element screenshot) | Matches `login-form-errors-…png` |
| TC-VIS-03 | projects page, mocked data, dates masked | Matches `projects-page-…png` |

## TC-RES: responsive (`tests/fundamentals/19-responsive-design.spec.ts`, @responsive, mobile + tablet projects)

| ID | Test | Expected result |
| --- | --- | --- |
| TC-RES-01 | login page has no sideways scroll | scrollWidth ≤ viewport width |
| TC-RES-02 | stacked layout on phone and tablet | Panel above form; code preview hidden |
| TC-RES-03…05 | login at 360×740, 1280×800, 1920×1080 | Error message shown at every size |
| TC-RES-06 | New Project reachable when signed in | Clicking it opens /projects/new (**fails on phone: DEF-01**) |
| TC-RES-07 | projects page has no sideways scroll | scrollWidth ≤ viewport (**fails on phone: DEF-01**) |

## TC-CG: Codegen (`tests/fundamentals/08-codegen-recorded.spec.ts`, @codegen)

| ID | Test | Expected result |
| --- | --- | --- |
| TC-CG-01 | wrong password shows an error, then open sign-up | "Invalid email or password."; the Create an account link can be clicked |

## TC-TAG: groups and tags (`tests/fundamentals/07-groups-and-tags.spec.ts`, @regression)

| ID | Test | Expected result |
| --- | --- | --- |
| TC-TAG-01 | has a login form (@smoke) | Login button visible; test has both @smoke and @regression |
| TC-TAG-02 | sign-up opens from the login page | URL is /register; test is not tagged @smoke |

## TC-EVID: screenshots and video (`tests/fundamentals/09-screenshots-and-video.spec.ts`, @regression)

| ID | Test | Expected result |
| --- | --- | --- |
| TC-EVID-01 | full-page and element screenshot | Both PNG files saved in `test-results/` |
| TC-EVID-02 | video is recorded | The page has a video |

## TC-REP: HTML report (`tests/fundamentals/10-html-report.spec.ts`, @regression)

| ID | Test | Expected result |
| --- | --- | --- |
| TC-REP-01 | steps, a note and attachments | Screenshot and page address attached to the test |

## TC-FIX: fixtures (`tests/fundamentals/12-fixtures.spec.ts`, @regression)

| ID | Test | Expected result |
| --- | --- | --- |
| TC-FIX-01 | built-in fixtures | page belongs to context; browserName is a known browser |
| TC-FIX-02 | page object and project fixtures | The ready project is listed |
| TC-FIX-03 | scannedProject fixture | Findings page shows 2 of 2 findings |

## TC-XB: cross-browser (`tests/fundamentals/18-cross-browser.spec.ts`, @regression)

| ID | Test | Expected result |
| --- | --- | --- |
| TC-XB-01 | browser matches the project | browserName equals the project name |
| TC-XB-02 | login form in every browser | "Invalid email or password." |

## TC-AI: Playwright and AI (`tests/playwright-and-ai/`, `ai` project)

| ID | File | Test | Expected result |
| --- | --- | --- | --- |
| TC-AI-01 | `00-seed` | seed | Login heading visible |
| TC-AI-02 | `03-generator-agent-login-empty-form` | Empty login form | Email and password errors visible |
| TC-AI-03 | `03-generator-agent-login-invalid-email` | Invalid email | Email error visible |
| TC-AI-04 | `03-generator-agent-signup-password-checklist` | Valid password meets every rule | All three rules show as met |
| TC-AI-05 | `03-generator-agent-signup-password-mismatch` | Different passwords | "Passwords do not match." |
| TC-AI-06 | `04-healer-agent-healed` | Healed: invalid email | Email error visible after the fix |
| TC-AI-07…10 | `05-comparison-manual` | The four scenarios with page objects | Same results as TC-AI-02…05 |
