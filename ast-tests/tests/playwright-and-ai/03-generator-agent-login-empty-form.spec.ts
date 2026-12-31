// spec: tests/playwright-and-ai/02-planner-agent-test-plan.md
// seed: tests/playwright-and-ai/00-seed.spec.ts

import { test, expect } from '@playwright/test';

// Start signed out: in this branch every browser test is logged in by default.
test.use({ storageState: { cookies: [], origins: [] } });

test.describe('Login form validation', () => {
  test('Empty login form shows both errors', async ({ page }) => {
    await page.goto('/login');

    // 1. Click "Log In" without filling in the form
    await page.getByRole('button', { name: 'Log In' }).click();
    await expect(page.getByText('Please enter a valid email')).toBeVisible();
    await expect(page.getByText('Please enter your password.')).toBeVisible();
  });
});
