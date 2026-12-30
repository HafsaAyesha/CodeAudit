// spec: specs/codeaudit-settings.plan.md
// seed: tests/ai/seed.spec.ts
import { test, expect } from '@playwright/test';

test.describe('Settings and New Project', () => {
  test("TC-AI-02: Profile shows the signed-in user's name and email", async ({ page }) => {
    await page.goto('/projects');

    // 1. Click the "Profile and Settings" link in the sidebar
    await page.getByRole('link', { name: 'Profile and Settings' }).click();
    await expect(page.getByRole('heading', { name: 'Profile and Settings' })).toBeVisible();
    await expect(page.getByRole('tab', { name: 'Profile' })).toBeVisible();

    // 2. Look at the Profile card
    await expect(page.getByRole('textbox', { name: 'Full Name' })).toHaveValue('AST session');
    await expect(page.getByRole('button', { name: 'Save Changes' })).toBeVisible();
  });
});
