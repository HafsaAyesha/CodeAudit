import { expect, test } from '../../fixtures/test-fixtures.ts'

// Seed test for the Playwright AI agents (planner, generator, healer).
// The agents run this first to get a ready page: the "chromium" project already loads the
// logged-in session from auth.setup.ts, so the page opens on Projects as a signed-in user.
test.describe('Seed', () => {
  test('TC-AI-01: seed', async ({ page }) => {
    await page.goto('/projects')
    await expect(page.getByRole('heading', { name: 'Projects', exact: true })).toBeVisible()
  })
})
