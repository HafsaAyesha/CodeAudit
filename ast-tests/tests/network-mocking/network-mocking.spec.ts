import { readFileSync } from 'node:fs'
import { expect, test, testData } from '../../fixtures/test-fixtures.ts'

// Network interception and API mocking with page.route().
// The page still runs the real CodeAudit frontend; each test fakes only the calls it names.
const mockProjects = JSON.parse(readFileSync(testData('mocks/mock-projects.json'), 'utf8'))

test.describe('Network interception and mocking', { tag: '@mocked' }, () => {
  test('TC-MOCK-01: mock the projects list with fake data', async ({ page, projectsPage }) => {
    await page.route('**/api/projects', (route) => route.fulfill({ json: mockProjects }))
    await projectsPage.goto()
    await expect(projectsPage.projectCards).toHaveCount(2)
    await expect(projectsPage.card('Mocked Payments Service')).toBeVisible()
    await expect(projectsPage.card('Mocked Inventory API')).toBeVisible()
  })

  test('TC-MOCK-02: mock an empty list to see the empty state', async ({ page, projectsPage }) => {
    await page.route('**/api/projects', (route) => route.fulfill({ json: [] }))
    await projectsPage.goto()
    await expect(projectsPage.emptyState).toBeVisible()
    await expect(projectsPage.projectCards).toHaveCount(0)
  })

  test('TC-MOCK-03: mock a server error to see the error message', async ({ page, projectsPage }) => {
    await page.route('**/api/projects', (route) =>
      route.fulfill({ status: 500, json: { detail: { code: 'server_error', message: 'Something went wrong on our side.' } } }),
    )
    await projectsPage.goto()
    await expect(page.getByRole('alert')).toContainText('Something went wrong on our side.')
  })

  test('TC-MOCK-04: change a real response before the page sees it', async ({ page, project }) => {
    await page.route('**/api/projects', async (route) => {
      const response = await route.fetch() // the backend's own answer
      const projects = await response.json()
      for (const p of projects) p.name = `${p.name} (edited by the test)`
      await route.fulfill({ response, json: projects })
    })
    await page.goto('/projects')
    await expect(page.getByRole('link', { name: `${project.name} (edited by the test)` })).toBeVisible()
  })

  test('TC-MOCK-05: a slow response (3 s) shows the loading spinner first', async ({ page, projectsPage }) => {
    await page.route('**/api/projects', async (route) => {
      await new Promise((resolve) => setTimeout(resolve, 3_000))
      await route.fulfill({ json: mockProjects })
    })
    // waitUntil: 'commit' returns as soon as navigation starts, so the check below cannot miss
    // the spinner on a slow machine (a normal goto waits for the whole page to load first).
    await page.goto('/projects', { waitUntil: 'commit' })
    await expect(page.getByRole('status')).toBeVisible() // "Loading…"
    await expect(projectsPage.projectCards).toHaveCount(2)
    await expect(page.getByRole('status')).toBeHidden()
  })

  test('TC-MOCK-06: block images and record the API calls the page makes', async ({ page }) => {
    const apiCalls: string[] = []
    page.on('request', (r) => {
      if (new URL(r.url()).pathname.startsWith('/api/')) apiCalls.push(`${r.method()} ${new URL(r.url()).pathname}`)
    })
    await page.route('**/*.png', (route) => route.abort()) // the logo is never downloaded
    const listLoaded = page.waitForResponse('**/api/projects')
    await page.goto('/projects')
    await listLoaded
    expect(apiCalls).toContain('GET /api/projects')
    // The logo image failed to load, so it has no width.
    const logo = page.locator('aside img').first()
    expect(await logo.evaluate((img: HTMLImageElement) => img.naturalWidth)).toBe(0)
  })

  test.describe('signed out', () => {
    test.use({ storageState: { cookies: [], origins: [] } })

    test('TC-MOCK-07: mock a locked account answer on login', async ({ page, loginPage }) => {
      const lockedUntil = new Date(Date.now() + 15 * 60_000).toISOString()
      await page.route('**/api/auth/login', (route) =>
        route.fulfill({
          status: 423,
          json: { detail: { code: 'locked', message: 'Locked', locked_until: lockedUntil } },
        }),
      )
      await loginPage.goto()
      await loginPage.login('anyone@example.com', 'Secret123')
      await expect(page.getByRole('alert')).toContainText('Too many failed attempts.')
      await expect(page.getByRole('link', { name: 'reset your password' })).toBeVisible()
    })
  })
})
