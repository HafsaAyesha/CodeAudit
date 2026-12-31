# Healer agent: broken test and fix

Test: `04-healer-agent-healed.spec.ts`, a copy of `03-generator-agent-login-invalid-email.spec.ts`.
It was broken on purpose by changing the button name from "Log In" to "Sign In".

| Step | Tool | Result |
| --- | --- | --- |
| 1. Run | `test_run` | Failed: `Test timeout of 60000ms exceeded`, waiting for `getByRole('button', { name: 'Sign In' })` |
| 2. Debug | `test_debug` | Paused on the failing click |
| 3. Inspect | `browser_snapshot` | The page has `button "Log In"`; there is no "Sign In" button |
| 4. Find the locator | `browser_generate_locator` | `getByRole('button', { name: 'Log In' })` |
| 5. Fix | edit the file | See below |
| 6. Run again | `test_run` | 1 passed |

**Cause:** the locator used a name that is not on the page. The app was right and the test was wrong.

```diff
-    await page.getByRole('button', { name: 'Sign In' }).click();
+    await page.getByRole('button', { name: 'Log In' }).click();
```
