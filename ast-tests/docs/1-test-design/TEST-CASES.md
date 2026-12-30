# Test case design

The IDs are the ones used in the lab report, and each test's title starts with its ID, so
`npx playwright test -g TC-LOC-01` runs one case. The backend is the mock backend unless
`AST_BACKEND_URL` is set; [README.md](../../README.md) says what that does and does not prove.

Each test case below is one Playwright test (data-driven cases are one row per data set).
**Pre** = precondition. "Signed in" means the session saved by `tests/setup/auth.setup.ts`.
"Project" and "scanned project" are the custom fixtures in `fixtures/test-fixtures.ts`.

## TC-SET: setup

| ID | Test | Pre | Steps | Expected result |
| --- | --- | --- | --- | --- |
| TC-SET-01 | log in once and save the session | Backend up | Register + verify a new user through the API, log in through the UI, save storageState | Projects page shows the user's name; `.auth/user.json` written |

## TC-LOC: locators (`tests/fundamentals/01-locators.spec.ts`, @smoke)

| ID | Test | Pre | Steps | Expected result |
| --- | --- | --- | --- | --- |
| TC-LOC-01 | CSS selectors find the login form | Signed out | Open /login; locate by tag.class, attribute, descendant and class | Heading, inputs, button, link found; 2 `.field` elements |
| TC-LOC-02 | XPath finds the same elements | Signed out | Locate by text(), @attribute, normalize-space(), contains(), following-sibling axis | All found; password input has type=password |
| TC-LOC-03 | built-in locators | Signed out | getByRole, getByLabel, getByText | Heading visible, email editable, button visible |
| TC-LOC-04 | chained and filtered locators | Signed in, project | CSS card list → filter by text → role inside; same card by XPath; first() | One matching card with Open and Edit buttons |

## TC-ACT: actions (`tests/fundamentals/02-actions.spec.ts`, @regression)

| ID | Test | Pre | Steps | Expected result |
| --- | --- | --- | --- | --- |
| TC-ACT-01 | fill, clear, type, press keys | Signed out | fill, clear, pressSequentially, Tab twice, keyboard.type, Enter | Focus moves link → password; "Invalid email or password." |
| TC-ACT-02 | click, hover, radio, select, upload | Signed in | Upload ZIP (setInputFiles), hover link, fill name, check Local radio, selectOption repository, click Create | Upload confirmed; project page opens |
| TC-ACT-03 | collapse and expand the sidebar | Signed in | Click Collapse, then Expand | Buttons swap each time |
| TC-ACT-04 | open a finding, Escape, filter | Scanned project | Click a finding, press Escape, select Severity = Critical | Drawer opens and closes; only CA-SEC-001 remains |

## TC-AST: assertions (`tests/fundamentals/03-assertions.spec.ts`, @regression)

| ID | Test | Pre | Steps | Expected result |
| --- | --- | --- | --- | --- |
| TC-AST-01 | page, text, value, state and attribute assertions | Signed out | Open /login, fill email | toHaveTitle, toHaveURL, toBeVisible, toHaveText, toContainText, toBeEmpty, toHaveAttribute, toBeEnabled, toHaveClass, toBeHidden, toHaveCount, toHaveValue, not.toBeEmpty all pass |
| TC-AST-02 | validation errors appear and disappear | Signed out | Submit empty form, then wrong credentials | Field errors visible, aria-invalid=true; then errors hidden and server error shown |
| TC-AST-03 | checkbox, count and soft assertions | Scanned project | Open Findings, soft-check a row, tick then untick its checkbox | 2 rows; row shows CRITICAL, name, Open; checkbox checked, then unchecked |

## TC-WAIT: auto-waiting and synchronization (`tests/fundamentals/04-waiting.spec.ts`, @regression)

| ID | Test | Pre | Steps | Expected result |
| --- | --- | --- | --- | --- |
| TC-WAIT-01 | waitForResponse | Project | Wait for GET /api/projects while opening /projects | 200; list contains the project; card visible |
| TC-WAIT-02 | waitForURL after Open | Project | Click Open on the card | URL is /projects/:id; "No scans yet" shown |
| TC-WAIT-03 | waitForRequest | Signed in | Change name on Profile and save | PUT /api/me body has the new name; "Profile updated." |
| TC-WAIT-04 | expect.poll for a scan | Project | Start scan in UI; poll /scans/current | Status COMPLETED within 150 s; page shows Completed |
| TC-WAIT-05 | waitForURL through sign-up | Signed out | Register in UI, enter emailed code | /verify-email then /login; "Email verified." |

## TC-NAV: navigation (`tests/fundamentals/05-navigation.spec.ts`, @smoke)

| ID | Test | Pre | Steps | Expected result |
| --- | --- | --- | --- | --- |
| TC-NAV-01 | goto, back, forward, reload | Signed in | /projects → Settings link → back → forward → reload | URLs match each step; still signed in after reload |
| TC-NAV-02 | settings tabs | Signed in | Click GitHub, Local Repositories, Profile tabs | URL changes to each tab |
| TC-NAV-03 | inside a project | Project | Click Findings, Scans, Settings, Dashboard | URL changes each time |
| TC-NAV-04 | redirects and 404 | Signed in | Open / and an unknown path | / → /projects; "Page not found" |

## TC-HOOK: hooks (`tests/hooks/hooks.spec.ts`, @regression)

| ID | Test | Pre | Steps | Expected result |
| --- | --- | --- | --- | --- |
| TC-HOOK-01 | project from beforeAll is listed | beforeAll made user + project; beforeEach logged in | Look at Projects | The project card is visible |
| TC-HOOK-02 | user from beforeAll in sidebar | same | Look at sidebar | Name and email shown; afterEach attaches a screenshot; afterAll deletes the account |

## TC-POM: page objects end to end (`tests/pom/main-journey.spec.ts`, @regression @e2e)

| ID | Test | Pre | Steps | Expected result |
| --- | --- | --- | --- | --- |
| TC-POM-01 | upload → project → scan → finding → delete | Signed in | Only page-object methods: upload ZIP, create project, start full scan, dashboard, findings, details, delete | 1 critical + 1 low open; 2 findings; drawer shows `return eval(x)`; project removed |

## TC-DDT: data-driven (`tests/data-driven/data-driven.spec.ts`, @regression)

| ID | Test | Data | Expected result |
| --- | --- | --- | --- |
| TC-DDT-01…04 | login form rejects bad input | `invalid-logins.json` (4 rows) | The right field error(s); stays on /login |
| TC-DDT-05…06 | server refuses wrong credentials | `wrong-credentials.json` (2 rows) | "Invalid email or password." |
| TC-DDT-07…11 | password checklist | `password-rules.csv` (5 rows) | Each rule shown as met / not met as in the CSV |

## TC-AUTH: authentication and session (`tests/auth/auth-session.spec.ts`, @smoke @auth)

| ID | Test | Pre | Expected result |
| --- | --- | --- | --- |
| TC-AUTH-01 | saved session opens Projects | storageState | Projects visible; GET /api/me is 200 |
| TC-AUTH-02 | session cookie is HttpOnly | storageState | Every cookie httpOnly; `document.cookie` empty |
| TC-AUTH-03 | second tab shares the session | storageState | Profile opens in a new tab |
| TC-AUTH-04 | new context has no session | none | Redirect to /login |
| TC-AUTH-05 | protected pages redirect | Signed out | 3 paths → /login; /api/me 401 |
| TC-AUTH-06 | log out ends the session | Own new user | /api/me 200 → logout → 401; /projects → /login |

## TC-MOCK: network interception and mocking (`tests/network-mocking/network-mocking.spec.ts`, @mocked)

| ID | Test | Route | Expected result |
| --- | --- | --- | --- |
| TC-MOCK-01 | fake projects list | fulfill `mock-projects.json` | 2 mocked cards |
| TC-MOCK-02 | empty list | fulfill `[]` | Empty state |
| TC-MOCK-03 | server error | fulfill 500 | Error alert with the message |
| TC-MOCK-04 | change a real response | fetch + edit + fulfill | Project name has "(edited by the test)" |
| TC-MOCK-05 | slow response | delay 3 s | Loading spinner, then cards, spinner hidden |
| TC-MOCK-06 | block images, record API calls | abort `*.png` | GET /api/projects recorded; logo width 0 |
| TC-MOCK-07 | locked account | fulfill 423 on login | "Too many failed attempts." and reset link |

## TC-API: API tests (`tests/api/codeaudit-api.spec.ts`, `tests/api/dummy-api.spec.ts`, @api)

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
| TC-API-13 | GET /api/notes (+ ?done=true) | List and filter work |
| TC-API-14 | GET /api/notes/:id and unknown id | 200 note; 404 |
| TC-API-15 | POST /api/notes | 201 with defaults; 422 without title |
| TC-API-16 | PUT /api/notes/:id | Whole note replaced; 422 / 404 cases |
| TC-API-17 | PATCH /api/notes/:id | Only sent fields change; 422 / 404 cases |
| TC-API-18 | DELETE /api/notes/:id | 204; then 404 |

## TC-VIS: visual regression (`tests/visual/visual.spec.ts`, @visual)

| ID | Test | Expected result |
| --- | --- | --- |
| TC-VIS-01 | login page | Matches `login-page-<browser>-linux.png` |
| TC-VIS-02 | login form with errors (element screenshot) | Matches `login-form-errors-…png` |
| TC-VIS-03 | projects page, mocked data, dates masked | Matches `projects-page-…png` |

## TC-RES: responsive (`tests/responsive/responsive.spec.ts`, @responsive, mobile + tablet projects)

| ID | Test | Expected result |
| --- | --- | --- |
| TC-RES-01 | login page has no sideways scroll | scrollWidth ≤ viewport width |
| TC-RES-02 | layout switch at 880 px | ≤ 880: panel above form, code preview hidden; else side by side |
| TC-RES-03…05 | login at 360×740, 1280×800, 1920×1080 | Error message shown at every size |
| TC-RES-06 | New Project reachable when signed in | Clicking it opens /projects/new (**fails on phone: DEF-01**) |
| TC-RES-07 | projects page has no sideways scroll | scrollWidth ≤ viewport (**fails on phone: DEF-01**) |

## TC-CG: Codegen (`tests/codegen/codegen-recorded.spec.ts`, @codegen)

| ID | Test | Expected result |
| --- | --- | --- |
| TC-CG-01 | wrong password, then Forgot password and Create account pages | Error shown; both pages open |

## TC-AI: AI agents (`tests/ai/`)

| ID | Test | Expected result |
| --- | --- | --- |
| TC-AI-01 | seed: open Projects as the saved user | Projects heading visible (the start page for the planner, generator and healer) |
| TC-AI-02 | Profile shows the signed-in user's name and email (generated) | Profile heading and tab visible; Full Name = "AST session"; Save Changes visible |
| TC-AI-03 | Change password is refused when the current password is wrong (generated) | All 4 password rules "(met)"; "Current password is incorrect." shown |
| TC-AI-04 | Create Project stays disabled until a source is ready (generated) | "Connect GitHub first."; Local repository dropdown; "No unlinked local repositories." and Upload one link; Cancel returns to Projects |
