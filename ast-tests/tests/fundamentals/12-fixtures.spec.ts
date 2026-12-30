import { expect, test } from '../../fixtures/test-fixtures.ts'

// Fixtures: a test names what it needs and Playwright prepares it.
// The custom fixtures are written in fixtures/test-fixtures.ts.
test.describe('Built-in and custom fixtures', { tag: '@regression' }, () => {
  test('built-in fixtures: page, context and browserName', async ({ page, context, browserName }) => {
    await page.goto('/login')
    expect(page.context()).toBe(context) // the page lives in this test's own context
    expect(['chromium', 'firefox', 'webkit']).toContain(browserName)
  })

  test('custom fixtures: a page object and a ready project', async ({ projectsPage, project }) => {
    // "project" was created before this line and is deleted again after the test.
    await projectsPage.goto()
    await expect(projectsPage.card(project.name)).toBeVisible()
  })

  test('a fixture built on another fixture: a scanned project', async ({ findingsPage, scannedProject }) => {
    test.setTimeout(180_000) // the fixture runs a real scan
    await findingsPage.goto(scannedProject.id)
    await expect(findingsPage.summary).toHaveText(/Showing 2 of 2 findings/)
  })
})
