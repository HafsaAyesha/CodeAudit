import { readFileSync } from 'node:fs'
import { expect, test, testData } from '../../fixtures/test-fixtures.ts'

// Network interception and API mocking with page.route().
// The page still runs the real CodeAudit frontend; only the chosen API calls are faked.
const mockProjects = JSON.parse(readFileSync(testData('mocks/mock-projects.json'), 'utf8'))

test.describe('Network interception and mocking', { tag: '@mocked' }, () => {
  test('mock the projects list with fake data', async ({ page, projectsPage }) => {
    await page.route('**/api/projects', (route) => route.fulfill({ json: mockProjects }))
    await projectsPage.goto()
    await expect(projectsPage.projectCards).toHaveCount(2)
    await expect(projectsPage.card('Mocked Payments Service')).toBeVisible()
    await expect(projectsPage.card('Mocked Inventory API')).toBeVisible()
  })

  test('mock an empty list to see the empty state', async ({ page, projectsPage }) => {
    await page.route('**/api/projects', (route) => route.fulfill({ json: [] }))
    await projectsPage.goto()
    await expect(projectsPage.emptyState).toBeVisible()
    await expect(projectsPage.projectCards).toHaveCount(0)
  })

  test('mock a server error to see the error message', async ({ page, projectsPage }) => {
    await page.route('**/api/projects', (route) =>
      route.fulfill({ status: 500, json: { detail: { code: 'server_error', message: 'Something went wrong on our side.' } } }),
    )
    await projectsPage.goto()
    await expect(page.getByRole('alert')).toContainText('Something went wrong on our side.')
  })

  test.describe('signed out', () => {
    test.use({ storageState: { cookies: [], origins: [] } })

    test('mock a locked account answer on login', async ({ page, loginPage }) => {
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
