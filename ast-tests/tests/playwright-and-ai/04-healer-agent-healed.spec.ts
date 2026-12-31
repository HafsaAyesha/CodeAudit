// spec: tests/playwright-and-ai/02-planner-agent-test-plan.md
// seed: tests/playwright-and-ai/00-seed.spec.ts

import { test, expect } from '@playwright/test';

// Start signed out: in this branch every browser test is logged in by default.
test.use({ storageState: { cookies: [], origins: [] } });

test.describe('Login form validation', () => {
  test('Healed: invalid email shows an email error', async ({ page }) => {
    await page.goto('/login');

    // 1. Type "not-an-email" in the Email field
    await page.getByRole('textbox', { name: 'Email' }).fill('not-an-email');

    // 2. Type "Secret123" in the Password field
    await page.getByRole('textbox', { name: 'Password' }).fill('Secret123');

    // 3. Click "Log In"
    await page.getByRole('button', { name: 'Log In' }).click();
    await expect(page.getByText('Please enter a valid email')).toBeVisible();
  });
});
