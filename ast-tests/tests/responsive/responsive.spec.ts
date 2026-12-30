import { expect, test } from '../../fixtures/test-fixtures.ts'

// Responsive design: these tests run in the "mobile" (Pixel 7) and "tablet" (iPad Mini) projects,
// and one test below also loops over custom screen sizes.
test.describe('Responsive design', { tag: '@responsive' }, () => {
  test.describe('signed out', () => {
    test.use({ storageState: { cookies: [], origins: [] } })

    test('TC-RES-01: login page fits the screen with no sideways scrolling', async ({ page, loginPage }) => {
      await loginPage.goto()
      await expect(loginPage.emailInput).toBeVisible()
      await expect(loginPage.loginButton).toBeInViewport()
      const scrollWidth = await page.evaluate(() => document.documentElement.scrollWidth)
      expect(scrollWidth).toBeLessThanOrEqual(page.viewportSize()!.width)
    })

    test('TC-RES-02: below 880 px the side panel stacks above the form and the code preview is hidden', async ({ page, loginPage }) => {
      await loginPage.goto()
      const width = page.viewportSize()!.width
      const aside = page.locator('.auth-aside')
      const form = page.locator('form')
      if (width <= 880) {
        await expect(page.locator('.auth-scan')).toBeHidden()
        const asideBox = (await aside.boundingBox())!
        const formBox = (await form.boundingBox())!
        expect(asideBox.y).toBeLessThan(formBox.y) // panel on top, form below
      } else {
        const asideBox = (await aside.boundingBox())!
        const formBox = (await form.boundingBox())!
        expect(Math.abs(asideBox.x - formBox.x)).toBeGreaterThan(100) // side by side
      }
    })

    for (const size of [
      { id: 'TC-RES-03', name: 'small phone', width: 360, height: 740 },
      { id: 'TC-RES-04', name: 'laptop', width: 1280, height: 800 },
      { id: 'TC-RES-05', name: 'large desktop', width: 1920, height: 1080 },
    ]) {
      test(`${size.id}: login works at ${size.name} size (${size.width}x${size.height})`, async ({ page, loginPage }) => {
        await page.setViewportSize({ width: size.width, height: size.height })
        await loginPage.goto()
        await loginPage.login('someone@example.com', 'Wrong12345')
        await expect(loginPage.errorAlert).toHaveText('Invalid email or password.')
      })
    }
  })

  // DEF-01 (docs/2-results/DEFECTS.md): on a phone the signed-in pages keep the full desktop sidebar, so the
  // content is squeezed and runs off the right edge. These two tests are expected to fail on the
  // "mobile" project until the defect is fixed; test.fail() records that without hiding it.
  test('TC-RES-06: projects page: the main actions are reachable on this device', async ({ page, projectsPage }, testInfo) => {
    test.fail(testInfo.project.name === 'mobile', 'DEF-01: sidebar does not collapse on phones')
    test.setTimeout(20_000)
    await projectsPage.goto()
    await expect(projectsPage.heading).toBeVisible()
    await projectsPage.newProjectButton.scrollIntoViewIfNeeded()
    await expect(projectsPage.newProjectButton).toBeVisible()
    await projectsPage.newProjectButton.click({ timeout: 5_000 })
    await expect(page).toHaveURL(/\/projects\/new$/)
  })

  test('TC-RES-07: projects page has no sideways scrolling', async ({ page, projectsPage }, testInfo) => {
    test.fail(testInfo.project.name === 'mobile', 'DEF-01: sidebar does not collapse on phones')
    await projectsPage.goto()
    const scrollWidth = await page.evaluate(() => document.documentElement.scrollWidth)
    expect(scrollWidth).toBeLessThanOrEqual(page.viewportSize()!.width)
  })
})
