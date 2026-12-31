// spec: tests/playwright-and-ai/02-planner-agent-test-plan.md
// seed: tests/playwright-and-ai/00-seed.spec.ts

import { test, expect } from '@playwright/test';

// Start signed out: in this branch every browser test is logged in by default.
test.use({ storageState: { cookies: [], origins: [] } });

test.describe('Sign-up form validation', () => {
  test('Valid password meets every rule', async ({ page }) => {
    await page.goto('/login');

    // 1. Click "Create an account"
    await page.getByRole('link', { name: 'Create an account' }).click();
    await expect(page.getByRole('heading', { name: 'Create your CodeAudit account' })).toBeVisible();

    // 2. Type "Secret123" in the Password field
    await page.getByRole('textbox', { name: 'Password', exact: true }).fill('Secret123');
    await expect(page.locator('body')).toMatchAriaSnapshot(`
      - list:
        - listitem: "At least 8 characters (met)"
        - listitem: "Contains a letter (met)"
        - listitem: "Contains a number (met)"
      `);
  });
});
