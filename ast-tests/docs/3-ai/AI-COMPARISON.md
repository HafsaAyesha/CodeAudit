# Manually written vs AI-generated tests

The manual tests are the suite in `tests/` (written by hand). The AI tests are the 3 tests the
generator agent wrote in `tests/ai/generated/` on 23 December 2026 (see [AI-AGENTS.md](AI-AGENTS.md)).

## Same feature, both ways: the Profile page

Manual (TC-WAIT-03, uses the `profilePage` page object):

```ts
await profilePage.goto()
const requestPromise = page.waitForRequest((r) => r.url().endsWith('/api/me') && r.method() === 'PUT')
await profilePage.changeName(newName)
expect((await requestPromise).postDataJSON()).toMatchObject({ full_name: newName })
await expect(profilePage.savedMessage).toBeVisible()
```

AI-generated (TC-AI-02, raw locators):

```ts
await page.getByRole('link', { name: 'Profile and Settings' }).click();
await expect(page.getByRole('heading', { name: 'Profile and Settings' })).toBeVisible();
await expect(page.getByRole('textbox', { name: 'Full Name' })).toHaveValue('AST session');
await expect(page.getByRole('button', { name: 'Save Changes' })).toBeVisible();
```

## Comparison

| Criterion | Manual (this suite) | AI-generated |
| --- | --- | --- |
| Focus | Mostly UI and end-to-end tests that check every lab requirement is met, plus 18 API tests | UI checks of the pages it explored (New Project, Profile) |
| Number of tests | 78 (55 UI in Chrome, 18 API, 7 responsive, setup; without the 3 AI tests) | 3 |
| Time | Written over several sessions (not timed) | About 5 minutes of agent tool calls for plan + 3 tests |
| Passed on first run | Most; 8 test-script problems were fixed while building (DEFECTS.md T1–T8) | 3 of 3 |
| Needed the healer | n/a | Only for the test broken on purpose: fixed in 1 cycle |
| Locator style | Role and label first; CSS and XPath where the lab asks; all in page objects | Role, label and text locators only, written inline |
| Page objects and fixtures | Yes: 8 page classes, a Sidebar component, custom fixtures | No: plain `page` |
| Test data | Unique users per test, JSON and CSV files, setup through the API | Hard-coded values ("AST session", "WrongPass1", a full URL) |
| Assertions per test | About 3 to 15 | 3 to 6 |
| Edge cases | Validation, wrong credentials, 401/404/422, mocked errors, slow responses | One negative case (wrong current password) |
| Missed checks | — | 2 plan checks not asserted (disabled button, invalid field) |
| Change one locator | One line in one page class | Every test that repeats the locator |
| Flakiness | No flaky tests in the full runs and in CI | 0 failures in 5 repeated runs |

## Conclusion

The AI agents were fast and accurate for simple page checks. In about five minutes the planner
explored two pages and wrote a clear plan, and the generator turned it into three tests that
passed on the first run and stayed stable. The healer found and fixed a broken locator by
itself. Its locators were good (role and label based), because the generator copies the code the
browser tools produce.

The manual suite is still needed for most of the lab. The AI tests cover only what the agent
saw, use hard-coded data, repeat locators instead of using page objects, and missed two checks
that had no matching tool. The manual tests cover full journeys, API calls, mocking, data-driven
cases and visual checks, and are easier to maintain. The best use is to let the AI draft simple
UI tests quickly and have a person review them and move them into page objects.
