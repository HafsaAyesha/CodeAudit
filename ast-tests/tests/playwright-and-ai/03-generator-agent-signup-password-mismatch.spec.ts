// spec: tests/playwright-and-ai/02-planner-agent-test-plan.md
// seed: tests/playwright-and-ai/00-seed.spec.ts

import { test, expect } from '@playwright/test';

// Start signed out: in this branch every browser test is logged in by default.
test.use({ storageState: { cookies: [], origins: [] } });

test.describe('Sign-up form validation', () => {
  test('Different passwords show an error', async ({ page }) => {
    await page.goto('/login');

    // 1. Click "Create an account"
    await page.getByRole('link', { name: 'Create an account' }).click();

    // 2. Type "Secret123" in the Password field
    await page.getByRole('textbox', { name: 'Password', exact: true }).fill('Secret123');

    // 3. Type "Different123" in the Confirm Password field
    await page.getByRole('textbox', { name: 'Confirm Password' }).fill('Different123');

    // 4. Click "Create Account"
    await page.getByRole('button', { name: 'Create Account' }).click();
    await expect(page.getByText('Passwords do not match.')).toBeVisible();
  });
});
