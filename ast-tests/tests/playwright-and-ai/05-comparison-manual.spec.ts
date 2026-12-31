import { expect, test } from '../../fixtures/test-fixtures.ts'

// Start signed out: in this branch every browser test is logged in by default.
test.use({ storageState: { cookies: [], origins: [] } })

// The same four scenarios as the 03-generator-agent-*.spec.ts files, written with page objects.
// Written by Claude without the generator agent, not by a person. Compared in 05-comparison-manual-vs-ai.md.
test.describe('Manual version: login and sign-up validation', () => {
  test('empty login form shows both errors', async ({ page, loginPage }) => {
    await loginPage.goto()
    await loginPage.loginButton.click()
    await expect(page.getByText('Please enter a valid email address.')).toBeVisible()
    await expect(page.getByText('Please enter your password.')).toBeVisible()
  })

  test('invalid email shows an email error', async ({ page, loginPage }) => {
    await loginPage.goto()
    await loginPage.login('not-an-email', 'Secret123')
    await expect(page.getByText('Please enter a valid email address.')).toBeVisible()
  })

  test('valid password meets every rule', async ({ page, registerPage }) => {
    await registerPage.goto()
    await registerPage.passwordInput.fill('Secret123')
    await expect(page.getByRole('listitem').filter({ hasText: '(met)' })).toHaveCount(3)
  })

  test('different passwords show an error', async ({ registerPage }) => {
    await registerPage.goto()
    await registerPage.fillForm('Test User', 'user@example.com', 'Secret123', 'Different123')
    await registerPage.createAccountButton.click()
    await expect(registerPage.fieldError('Confirm Password')).toHaveText('Passwords do not match.')
  })
})
