import { expect, test } from '@playwright/test'

// Start signed out: in this branch every browser test is logged in by default.
test.use({ storageState: { cookies: [], origins: [] } })

// Seed test: the planner and generator agents start from this page (the login page, signed out).
test('seed', async ({ page }) => {
  await page.goto('/login')
  await expect(page.getByRole('heading', { name: 'Log in to CodeAudit' })).toBeVisible()
})
