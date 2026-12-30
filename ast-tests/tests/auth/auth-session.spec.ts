import { expect, test } from '../../fixtures/test-fixtures.ts'
import { registerAndVerify } from '../../helpers/api.ts'
import { newUser } from '../../helpers/users.ts'

// Authentication and session management.
// Most tests in this suite start logged in from the session saved by auth.setup.ts (storageState).
test.describe('Authentication and session', { tag: ['@smoke', '@auth'] }, () => {
  test('TC-AUTH-01: a saved session (storageState) opens Projects without logging in', async ({ page, projectsPage }) => {
    await page.goto('/projects')
    await expect(projectsPage.heading).toBeVisible()
    const me = await page.request.get('/api/me')
    expect(me.status()).toBe(200)
  })

  test('TC-AUTH-02: the session cookie is HttpOnly so page scripts cannot read it', async ({ page, context }) => {
    await page.goto('/projects')
    const cookies = await context.cookies()
    expect(cookies.length).toBeGreaterThan(0)
    for (const cookie of cookies) expect(cookie.httpOnly).toBe(true)
    expect(await page.evaluate(() => document.cookie)).toBe('')
  })

  test('TC-AUTH-03: a second tab in the same browser shares the session', async ({ context }) => {
    const secondTab = await context.newPage()
    await secondTab.goto('/settings/profile')
    await expect(secondTab.getByLabel('Full Name')).toBeVisible()
  })

  test('TC-AUTH-04: a new browser context has no session and is sent to Log In', async ({ browser }) => {
    const freshContext = await browser.newContext({ storageState: { cookies: [], origins: [] } })
    const page = await freshContext.newPage()
    await page.goto('/projects')
    await expect(page).toHaveURL(/\/login$/)
    await freshContext.close()
  })

  test.describe('signed out', () => {
    test.use({ storageState: { cookies: [], origins: [] } })

    test('TC-AUTH-05: protected pages redirect to Log In', async ({ page, loginPage }) => {
      for (const path of ['/projects', '/settings/profile', '/projects/new']) {
        await page.goto(path)
        await expect(page).toHaveURL(/\/login$/)
        await expect(loginPage.heading).toBeVisible()
      }
      expect((await page.request.get('/api/me')).status()).toBe(401)
    })

    test('TC-AUTH-06: log in, then log out ends the session', { tag: '@cross-browser' }, async ({ page, loginPage, sidebar }) => {
      // Its own user, so logging out does not end the shared session of the other tests.
      const user = newUser('logout')
      await registerAndVerify(page.request, user)
      await loginPage.goto()
      await loginPage.login(user.email, user.password)
      await page.waitForURL('**/projects')
      expect((await page.request.get('/api/me')).status()).toBe(200)

      await sidebar.logout()
      await expect(loginPage.heading).toBeVisible()
      expect((await page.request.get('/api/me')).status()).toBe(401)
      await page.goto('/projects')
      await expect(page).toHaveURL(/\/login$/) // the old session no longer works
    })
  })
})
