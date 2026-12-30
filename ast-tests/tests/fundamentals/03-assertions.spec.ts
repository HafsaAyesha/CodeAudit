import { EXPECTED, expect, test } from '../../fixtures/test-fixtures.ts'

// Assertions: Playwright's web-first assertions (they retry until they pass or time out).
test.describe('Assertions', { tag: '@regression' }, () => {
  test.describe('signed out', () => {
    test.use({ storageState: { cookies: [], origins: [] } })

    test('TC-AST-01: page, text, value, state and attribute assertions on the login page', { tag: '@cross-browser' }, async ({ page, loginPage }) => {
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

    test('TC-AST-02: validation errors appear and disappear', async ({ loginPage, page }) => {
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

  test('TC-AST-03: checkbox, count and soft assertions on a scanned project', async ({ page, findingsPage, scannedProject }) => {
    await findingsPage.goto(scannedProject.id)
    await expect(findingsPage.heading).toBeVisible()
    await expect(findingsPage.summary).toHaveText(/Showing 2 of 2 findings/)
    await expect(page.locator('tbody tr')).toHaveCount(2) // number of table rows

    // Soft assertions record a failure but let the test go on, so one run shows every problem.
    const row = findingsPage.row(EXPECTED.unsafeEval.rule, EXPECTED.unsafeEval.location)
    await expect.soft(row).toContainText('CRITICAL')
    await expect.soft(row).toContainText(EXPECTED.unsafeEval.name)
    await expect.soft(row).toContainText('Open')

    const checkbox = row.getByRole('checkbox')
    await expect(checkbox).not.toBeChecked()
    await checkbox.check()
    await expect(checkbox).toBeChecked()
    await checkbox.uncheck()
    await expect(checkbox).not.toBeChecked()

    // Generic (non-web) assertions on API data.
    const me = await (await page.request.get('/api/me')).json()
    expect(me.email).toContain('@example.com')
    expect(me).toHaveProperty('full_name')
  })
})
