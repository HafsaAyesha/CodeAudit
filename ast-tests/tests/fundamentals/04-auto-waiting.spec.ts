import { expect, test } from '../../fixtures/test-fixtures.ts'

// Auto-waiting and synchronization. Playwright waits for elements by itself;
// waitForURL and waitForResponse wait for a page change or an API answer.
test.describe('Auto-waiting and synchronization', { tag: '@regression' }, () => {
  test('auto-waiting: the project appears without a manual wait', async ({ page, project }) => {
    await page.goto('/projects')
    await expect(page.getByRole('link', { name: project.name })).toBeVisible() // retries until visible
  })

  test('waitForURL: clicking Open goes to the project page', async ({ page, projectsPage, project }) => {
    await projectsPage.goto()
    await projectsPage.openProject(project.name)
    await page.waitForURL(`**/projects/${project.id}`)
    await expect(page.getByRole('heading', { name: 'No scans yet' })).toBeVisible()
  })

  test('waitForResponse: the projects list comes from the API', async ({ page }) => {
    const responsePromise = page.waitForResponse('**/api/projects') // start waiting before the page asks
    await page.goto('/projects')
    const response = await responsePromise
    expect(response.status()).toBe(200)
  })
})
