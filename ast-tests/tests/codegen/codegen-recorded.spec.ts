// Recorded with Playwright Codegen on 23 Dec 2026:
//   npx playwright codegen --target playwright-test --viewport-size 900,800 http://127.0.0.1:4174/login
// The steps and assertions below are exactly what Codegen wrote (see the Inspector screenshot in
// docs/4-final-report/screenshots/22-codegen-inspector.png). Only three things were changed by hand:
// the test name, the @codegen tag, and starting signed out (storageState).
import { test, expect } from '@playwright/test';

test.use({
  storageState: { cookies: [], origins: [] }, // added: start signed out
  viewport: {
    height: 800,
    width: 900
  }
});

test('TC-CG-01: codegen: wrong password, then open the forgot-password and sign-up pages', { tag: '@codegen' }, async ({ page }) => {
  await page.goto('http://127.0.0.1:4174/login');
  await page.getByRole('textbox', { name: 'Email' }).click();
  await page.getByRole('textbox', { name: 'Email' }).fill('codegen@example.com');
  await page.getByRole('textbox', { name: 'Password' }).click();
  await page.getByRole('textbox', { name: 'Password' }).fill('Wrong12345');
  await page.getByRole('button', { name: 'Log In' }).click();
  await expect(page.getByRole('alert')).toContainText('Invalid email or password.');
  await page.getByRole('link', { name: 'Forgot password?' }).click();
  await expect(page.getByRole('heading', { name: 'Reset your password' })).toBeVisible();
  await page.getByRole('link', { name: '← Back to Log In' }).click();
  await page.getByRole('link', { name: 'Create an account' }).click();
  await expect(page.getByRole('heading', { name: 'Create your CodeAudit account' })).toBeVisible();
});