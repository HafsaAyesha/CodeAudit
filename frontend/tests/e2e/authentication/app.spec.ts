import { expect, test } from '@playwright/test'

// Smoke test of the real stack: no API call is intercepted or mocked.
test('login screen renders and the frontend reaches the real backend', async ({ page }) => {
  const ready = await page.request.get('/api/health/ready')
  expect(ready.status()).toBe(200)
  expect(await ready.json()).toEqual({ status: 'ok', database: 'ok' })

  // An anonymous visitor's session check is answered by the backend through the Vite proxy.
  const me = page.waitForResponse((r) => r.url().endsWith('/api/me'))
  await page.goto('/projects')
  expect((await me).status()).toBe(401)

  await expect(page).toHaveURL(/\/login$/)
  await expect(page.getByRole('heading', { name: 'Log in to CodeAudit' })).toBeVisible()
  await expect(page.getByLabel('Email')).toBeVisible()
  await expect(page.getByLabel('Password')).toBeVisible()
})
