import { request as playwrightRequest } from '@playwright/test'
import { expect, test } from '../../fixtures/test-fixtures.ts'
import { loginViaApi, registerAndVerify } from '../../helpers/api.ts'
import { newUser } from '../../helpers/users.ts'

// Test hooks: beforeAll / beforeEach / afterEach / afterAll.
test.describe('Test hooks', { tag: '@regression' }, () => {
  test.use({ storageState: { cookies: [], origins: [] } }) // start signed out; beforeEach logs in

  const user = newUser('hooks')

  // Runs once, before all tests: create the user through the API.
  test.beforeAll(async () => {
    const api = await playwrightRequest.newContext({ baseURL: 'http://127.0.0.1:4174' })
    await registerAndVerify(api, user)
    await api.dispose()
  })

  // Runs before every test: log in through the UI.
  test.beforeEach(async ({ loginPage, page }) => {
    await loginPage.goto()
    await loginPage.login(user.email, user.password)
    await page.waitForURL('**/projects')
  })

  // Runs after every test: attach a screenshot to the HTML report.
  test.afterEach(async ({ page }, testInfo) => {
    await testInfo.attach('final page', { body: await page.screenshot(), contentType: 'image/png' })
  })

  // Runs once, after all tests: delete the user, so no test data is left behind.
  test.afterAll(async () => {
    const api = await playwrightRequest.newContext({ baseURL: 'http://127.0.0.1:4174' })
    await loginViaApi(api, user)
    await api.post('/api/me/delete', { data: { password: user.password } })
    await api.dispose()
  })

  test('the new user has no projects yet', async ({ projectsPage }) => {
    await expect(projectsPage.emptyState).toBeVisible()
  })

  test('the sidebar shows the user created in beforeAll', async ({ page }) => {
    await expect(page.getByText(user.fullName)).toBeVisible()
    await expect(page.getByText(user.email)).toBeVisible()
  })
})
