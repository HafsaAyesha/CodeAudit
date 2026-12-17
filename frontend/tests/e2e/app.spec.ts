import { expect, test } from '@playwright/test'

test('login screen renders in Chromium', async ({ page }) => {
  await page.route('**/api/**', (route) =>
    route.fulfill({
      status: 401,
      contentType: 'application/json',
      body: JSON.stringify({ detail: { code: 'unauthorized', message: 'Not authenticated' } }),
    }),
  )

  await page.goto('/login')

  await expect(page.getByRole('heading', { name: 'Log in to CodeAudit' })).toBeVisible()
  await expect(page.getByLabel('Email')).toBeVisible()
  await expect(page.getByLabel('Password')).toBeVisible()
})