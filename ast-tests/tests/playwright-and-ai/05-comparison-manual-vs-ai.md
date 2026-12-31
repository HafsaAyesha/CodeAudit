# Manually written vs AI-generated tests

Both sides test the same four scenarios from `02-planner-agent-test-plan.md`.

- **Manual style:** `05-comparison-manual.spec.ts`
- **AI-generated:** the four `03-generator-agent-*.spec.ts` files

> **Who wrote what:** Claude wrote both sides. The "manual style" file was written directly from the
> test plan with this suite's page objects, without the generator agent or a browser. So this compares
> two ways of writing tests, not a person with an AI, and no human writing time was measured.

## The same step, both ways

```ts
// Manual style: the page object knows the locators
await loginPage.login('not-an-email', 'Secret123')

// AI-generated: every locator is in the test
await page.getByRole('textbox', { name: 'Email' }).fill('not-an-email');
await page.getByRole('textbox', { name: 'Password' }).fill('Secret123');
await page.getByRole('button', { name: 'Log In' }).click();
```

## Comparison

Measured on 30 December 2026 in Google Chrome on the `testing` branch, each test run five times. The
line counts leave out the "start signed out" lines added to each file for this branch.

| Criterion | Manual style | AI-generated |
| --- | --- | --- |
| Tests | 4 in 1 file | 4 in 4 files |
| Lines of code | 31, plus the page classes | 81 |
| Passed | 20 of 20 runs | 20 of 20 runs |
| Average time per test | 2.2 s | 2.3 s |
| Time to write | Not measured | About 6 s of browser tool time per test; the AI's thinking time was not measured |
| Locators | In page classes: label, role and one XPath | In each test: role and text |
| Page objects and fixtures | Yes | No |
| If the Log In button is renamed | Change 1 line in `LoginPage.ts` | Change 2 files |
| Link to the test plan | None | Each step has a comment from the plan |

## Conclusion

The AI-generated tests worked the first time, used good role locators, and are easy to follow because
every step has a comment. Their weakness is repetition: the same locators appear in several files, so
one change in the app means several edits. The manual style is shorter and easier to maintain because
the locators are in page classes, but those classes have to be written first.

A person still has to review AI tests. For example, exploring the app showed that an empty sign-up form is
sent to the server instead of being stopped in the browser, and someone has to decide whether that is a defect.
