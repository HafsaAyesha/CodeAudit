import { request as playwrightRequest } from '@playwright/test'
import { expect, test } from '../../fixtures/test-fixtures.ts'
import { createProject, registerAndVerify, uploadRepository } from '../../helpers/api.ts'
import { newUser, type User } from '../../helpers/users.ts'
import { testData } from '../../fixtures/test-fixtures.ts'

// Test hooks: beforeAll / beforeEach / afterEach / afterAll.
// This group uses its own user, created once in beforeAll, and logs in before each test.
test.describe('Test hooks', { tag: '@regression' }, () => {
  test.use({ storageState: { cookies: [], origins: [] } }) // start signed out; beforeEach logs in

  let user: User
  let projectName: string

  test.beforeAll(async () => {
    // Runs once before all tests in this group: create a user with one project, through the API.
    user = newUser('hooks')
    projectName = `Hooks project ${Date.now()}`
    const api = await playwrightRequest.newContext({ baseURL: 'http://127.0.0.1:4174' })
    await registerAndVerify(api, user)
    await api.post('/api/auth/login', { data: { email: user.email, password: user.password } })
    const repo = await uploadRepository(api, `hooks-repo-${Date.now()}`, testData('repositories/sample-repo-v1.zip'))
    await createProject(api, projectName, repo.id)
    await api.dispose()
  })

  test.beforeEach(async ({ loginPage, page }) => {
    // Runs before every test: log in through the UI.
    await loginPage.goto()
    await loginPage.login(user.email, user.password)
    await page.waitForURL('**/projects')
  })

  test.afterEach(async ({ page }, testInfo) => {
    // Runs after every test: attach a full-page screenshot to the HTML report.
    await testInfo.attach('final page', { body: await page.screenshot({ fullPage: true }), contentType: 'image/png' })
  })

  test.afterAll(async () => {
    // Runs once at the end: delete the user's account so no test data is left behind.
    const api = await playwrightRequest.newContext({ baseURL: 'http://127.0.0.1:4174' })
    await api.post('/api/auth/login', { data: { email: user.email, password: user.password } })
    await api.post('/api/me/delete', { data: { password: user.password } })
    await api.dispose()
  })

  test('TC-HOOK-01: the project made in beforeAll is listed', async ({ projectsPage }) => {
    await expect(projectsPage.card(projectName)).toBeVisible()
  })

  test('TC-HOOK-02: the user from beforeAll is shown in the sidebar', async ({ page }) => {
    await expect(page.getByText(user.fullName)).toBeVisible()
    await expect(page.getByText(user.email)).toBeVisible()
  })
})
