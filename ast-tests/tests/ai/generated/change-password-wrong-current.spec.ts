// spec: specs/codeaudit-settings.plan.md
// seed: tests/ai/seed.spec.ts
import { test, expect } from '@playwright/test';

test.describe('Settings and New Project', () => {
  test('TC-AI-03: Change password is refused when the current password is wrong', async ({ page }) => {
    // 1. Open /settings/profile
    await page.goto('http://127.0.0.1:4174/settings/profile');
    await expect(page.getByRole('heading', { name: 'Change password' })).toBeVisible();

    // 2. Fill "Current Password" with "WrongPass1", and "New Password" and "Confirm New Password" with "NewPass123"
    await page.getByRole('textbox', { name: 'Current Password' }).fill('WrongPass1');
    await page.getByRole('textbox', { name: 'New Password', exact: true }).fill('NewPass123');
    await page.getByRole('textbox', { name: 'Confirm New Password' }).fill('NewPass123');
    await expect(page.locator('body')).toMatchAriaSnapshot(`
      - list:
        - listitem: "At least 8 characters (met)"
        - listitem: "Contains a letter (met)"
        - listitem: "Contains a number (met)"
        - listitem: "Different from your current password (met)"
      `);

    // 3. Click "Change Password"
    await page.getByRole('button', { name: 'Change Password' }).click();
    await expect(page.getByText('Current password is incorrect.').first()).toBeVisible();
  });
});
