import { expect, test } from '../../fixtures/test-fixtures.ts'

// Locators: CSS selectors, XPath, and Playwright's built-in role/label/text locators.
test.describe('Locators', { tag: '@smoke' }, () => {
  test.describe('on the login page (signed out)', () => {
    test.use({ storageState: { cookies: [], origins: [] } })

    test('TC-LOC-01: CSS selectors find the login form', async ({ page }) => {
      await page.goto('/login')
      await expect(page.locator('h1.auth-title')).toHaveText('Log in to CodeAudit') // tag + class
      await expect(page.locator('input[type="email"]')).toBeVisible() // attribute
      await expect(page.locator('input[autocomplete="current-password"]')).toBeVisible()
      await expect(page.locator('form button[type="submit"]')).toHaveText('Log In') // descendant
      await expect(page.locator('a[href="/register"]')).toHaveText('Create an account')
      await expect(page.locator('.field')).toHaveCount(2) // class, many matches
    })

    test('TC-LOC-02: XPath finds the same elements', async ({ page }) => {
      await page.goto('/login')
      await expect(page.locator('xpath=//h1[text()="Log in to CodeAudit"]')).toBeVisible()
      await expect(page.locator('//input[@type="email"]')).toBeVisible() // "xpath=" is optional for //
      await expect(page.locator('//button[normalize-space()="Log In"]')).toBeEnabled()
      await expect(page.locator('//a[contains(@href, "forgot-password")]')).toHaveText('Forgot password?')
      // Axes: from the "Password" label to the input after it.
      await expect(page.locator('//label[text()="Password"]/following-sibling::input')).toHaveAttribute('type', 'password')
    })

    test('TC-LOC-03: built-in locators: role, label and text', async ({ page }) => {
      await page.goto('/login')
      await expect(page.getByRole('heading', { name: 'Log in to CodeAudit' })).toBeVisible()
      await expect(page.getByLabel('Email')).toBeEditable()
      await expect(page.getByRole('button', { name: 'Log In' })).toBeVisible()
      await expect(page.getByText('New to CodeAudit?')).toBeVisible()
    })
  })

  test('TC-LOC-04: chained and filtered locators on the projects page', async ({ page, project }) => {
    await page.goto('/projects')
    // CSS for the card list, then filter by text, then a role inside it.
    const card = page.locator('.project-card').filter({ hasText: project.name })
    await expect(card).toHaveCount(1)
    await expect(card.getByRole('button', { name: 'Open' })).toBeVisible()
    // The same card with XPath.
    const byXPath = page.locator(`//div[contains(@class,"project-card")][.//a[text()="${project.name}"]]`)
    await expect(byXPath.locator('xpath=.//button[text()="Edit"]')).toBeVisible()
    // nth / first / last
    await expect(page.locator('aside.side nav a').first()).toHaveText('Projects')
  })
})
