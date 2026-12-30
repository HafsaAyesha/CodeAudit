import { readFileSync } from 'node:fs'
import { expect, test, testData } from '../../fixtures/test-fixtures.ts'

// Visual regression: compare the page with a saved baseline image (visual.spec.ts-snapshots/ next to this file).
// First run, or after an intended design change: npm run update-snapshots
// Pages with changing data use mocked API answers, so the picture is the same on every run.
const mockProjects = JSON.parse(readFileSync(testData('mocks/mock-projects.json'), 'utf8'))
const mockUser = { full_name: 'Visual Tester', email: 'visual@example.com' }

test.describe('Visual regression', { tag: '@visual' }, () => {
  test.beforeEach(async ({ page }) => {
    // The app loads its web fonts from Google Fonts, which can arrive late or in a different
    // version on another machine. Blocking them makes every run use the same built-in font,
    // so the screenshots only change when CodeAudit's own pages change.
    await page.route(/fonts\.(googleapis|gstatic)\.com/, (route) => route.abort())
  })

  test.describe('signed out', () => {
    test.use({ storageState: { cookies: [], origins: [] } })

    test('TC-VIS-01: login page looks the same', async ({ page, loginPage }) => {
      await loginPage.goto()
      await expect(page).toHaveScreenshot('login-page.png', { fullPage: true, animations: 'disabled' })
    })

    test('TC-VIS-02: login form with errors looks the same', async ({ loginPage }) => {
      await loginPage.goto()
      await loginPage.loginButton.click()
      // Screenshot of one element only: the form card.
      await expect(loginPage.page.locator('form')).toHaveScreenshot('login-form-errors.png', { animations: 'disabled' })
    })
  })

  test('TC-VIS-03: projects page with mocked data looks the same', async ({ page, projectsPage }) => {
    await page.route('**/api/me', async (route) => {
      const real = await (await route.fetch()).json()
      await route.fulfill({ json: { ...real, ...mockUser } })
    })
    await page.route('**/api/projects', (route) => route.fulfill({ json: mockProjects }))
    await projectsPage.goto()
    await expect(projectsPage.projectCards).toHaveCount(2)
    await expect(page).toHaveScreenshot('projects-page.png', {
      animations: 'disabled',
      mask: [page.locator('.muted.small')], // hide the dates, which depend on the time zone
    })
  })
})
