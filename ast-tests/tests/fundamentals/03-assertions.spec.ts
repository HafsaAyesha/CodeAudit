import { expect, test } from '../../fixtures/test-fixtures.ts'

// Assertions: Playwright's web-first assertions (they retry until they pass or time out).
test.describe('Assertions', { tag: '@regression' }, () => {
  test.describe('signed out', () => {
    test.use({ storageState: { cookies: [], origins: [] } })

    test('page, text, value, state and attribute assertions on the login page', async ({ page, loginPage }) => {
      await loginPage.goto()
      await expect(page).toHaveTitle(/CodeAudit/) // page title
      await expect(page).toHaveURL(/\/login$/) // URL
      await expect(loginPage.heading).toBeVisible() // visible
      await expect(loginPage.heading).toHaveText('Log in to CodeAudit') // exact text
      await expect(loginPage.createAccountLink).toContainText('account') // part of the text
      await expect(loginPage.emailInput).toBeEmpty() // empty input
      await expect(loginPage.emailInput).toHaveAttribute('type', 'email') // attribute
      await expect(loginPage.loginButton).toBeEnabled() // enabled
      await expect(loginPage.loginButton).toHaveClass(/btn/) // CSS class
      await expect(loginPage.errorAlert).toBeHidden() // hidden: no error yet
      await expect(loginPage.errorAlert).toHaveCount(0)

      await loginPage.emailInput.fill('someone@example.com')
      await expect(loginPage.emailInput).toHaveValue('someone@example.com') // value
      await expect(loginPage.emailInput).not.toBeEmpty() // negated assertion
    })

    test('validation errors appear and disappear', async ({ loginPage, page }) => {
      await loginPage.goto()
      await loginPage.loginButton.click() // submit an empty form
      const emailError = page.getByText('Please enter a valid email address.')
      const passwordError = page.getByText('Please enter your password.')
      await expect(emailError).toBeVisible()
      await expect(passwordError).toBeVisible()
      await expect(loginPage.emailInput).toHaveAttribute('aria-invalid', 'true')

      await loginPage.login('someone@example.com', 'Wrong12345')
      await expect(emailError).toBeHidden() // toBeHidden after fixing the fields
      await expect(passwordError).toBeHidden()
      await expect(loginPage.errorAlert).toHaveText('Invalid email or password.')
    })
  })
})
