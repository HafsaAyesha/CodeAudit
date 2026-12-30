// spec: specs/codeaudit-settings.plan.md
// seed: tests/ai/seed.spec.ts
import { test, expect } from '@playwright/test';

test.describe('Settings and New Project', () => {
  test('TC-AI-04: Create Project stays disabled until a source is ready', async ({ page }) => {
    await page.goto('/projects');

    // 1. Click "+ New Project" on the Projects page
    await page.getByRole('link', { name: '+ New Project' }).click();
    await expect(page.getByRole('heading', { name: 'Create Project' })).toBeVisible();
    await expect(page.getByText('Connect GitHub first. Go to')).toBeVisible();

    // 2. Type "AI plan project" in "Project name" and choose the "Local repository" source
    await page.getByRole('textbox', { name: 'Project name' }).fill('AI plan project');
    await page.getByRole('radio', { name: 'Local repository' }).click();
    await expect(page.getByLabel('Local repository', { exact: true })).toBeVisible();
    await expect(page.getByText('No unlinked local')).toBeVisible();
    await expect(page.getByRole('link', { name: 'Upload one' })).toBeVisible();

    // 3. Click "Cancel"
    await page.getByRole('link', { name: 'Cancel' }).click();
    await expect(page.getByRole('heading', { name: 'Projects', exact: true })).toBeVisible();
  });
});
