import { test, expect } from '@playwright/test';

// Recorded with Playwright Codegen (see 08-codegen-how-to-record.md). The steps are exactly as recorded.
// Added by hand: the test name, the tag and the next line, which makes the test start signed out.
test.use({ storageState: { cookies: [], origins: [] } });

test('codegen: wrong password shows an error, then open sign-up', { tag: '@codegen' }, async ({ page }) => {
  await page.goto('http://127.0.0.1:4174/login');
  await page.getByRole('textbox', { name: 'Email' }).click();
  await page.getByRole('textbox', { name: 'Email' }).fill('codegen@example.com');
  await page.getByRole('textbox', { name: 'Password' }).click();
  await page.getByRole('textbox', { name: 'Password' }).fill('Wrong12345');
  await page.getByRole('button', { name: 'Log In' }).click();
  await expect(page.getByRole('alert')).toContainText('Invalid email or password.');
  await page.getByRole('link', { name: 'Create an account' }).click();
});
