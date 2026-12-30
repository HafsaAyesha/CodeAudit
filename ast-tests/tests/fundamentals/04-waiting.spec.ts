import { expect, test } from '../../fixtures/test-fixtures.ts'
import { newUser } from '../../helpers/users.ts'

// Auto-waiting and synchronization. Playwright already waits for elements to be ready before
// it acts; these tests show the explicit waits for network responses, URLs and slow work.
test.describe('Auto-waiting and synchronization', { tag: '@regression' }, () => {
  test('TC-WAIT-01: waitForResponse: the projects list comes from the API', async ({ page, project }) => {
    // Start waiting BEFORE the action that triggers the request.
    const responsePromise = page.waitForResponse((r) => r.url().endsWith('/api/projects') && r.request().method() === 'GET')
    await page.goto('/projects')
    const response = await responsePromise
    expect(response.status()).toBe(200)
    const projects = (await response.json()) as { name: string }[]
    expect(projects.map((p) => p.name)).toContain(project.name)
    // Auto-waiting: toBeVisible retries until the card has rendered.
    await expect(page.getByRole('link', { name: project.name })).toBeVisible()
  })

  test('TC-WAIT-02: waitForURL after clicking Open on a project', async ({ page, projectsPage, project }) => {
    await projectsPage.goto()
    await projectsPage.openProject(project.name)
    await page.waitForURL(`**/projects/${project.id}`)
    await expect(page.getByRole('heading', { name: 'No scans yet' })).toBeVisible()
  })

  test('TC-WAIT-03: waitForRequest checks what the page sends', async ({ page, profilePage }) => {
    await profilePage.goto()
    const requestPromise = page.waitForRequest((r) => r.url().endsWith('/api/me') && r.method() === 'PUT')
    const newName = `AST waiting ${Date.now()}`
    await profilePage.changeName(newName)
    const request = await requestPromise
    expect(request.postDataJSON()).toMatchObject({ full_name: newName })
    await expect(profilePage.savedMessage).toBeVisible()
  })

  test('TC-WAIT-04: expect.poll waits for a scan to finish', async ({ page, dashboardPage, project }) => {
    test.setTimeout(180_000)
    await dashboardPage.goto(project.id)
    await dashboardPage.startScanButton.click()
    await dashboardPage.scanDialog.getByRole('button', { name: 'Start Scan' }).click()
    // Poll the API every second until the scan has completed (up to 150 s).
    await expect
      .poll(async () => (await (await page.request.get(`/api/projects/${project.id}/scans/current`)).json())?.status, {
        timeout: 150_000,
        intervals: [1_000],
      })
      .toBe('COMPLETED')
    // locator.waitFor: wait until the page shows it too.
    await page.getByText('Completed', { exact: true }).first().waitFor({ state: 'visible' })
  })

  test.describe('signed out', () => {
    test.use({ storageState: { cookies: [], origins: [] } })

    test('TC-WAIT-05: waitForURL through sign-up and email verification', async ({ page, registerPage }) => {
      const user = newUser('wait')
      await registerPage.goto()
      await registerPage.register(user) // uses waitForURL('**/verify-email') and ('**/login') inside
      await expect(page).toHaveURL(/\/login$/)
      await expect(page.getByText('Email verified. Please log in.')).toBeVisible()
    })
  })
})
