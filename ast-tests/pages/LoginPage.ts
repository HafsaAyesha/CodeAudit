import { expect, type Locator, type Page } from '@playwright/test'

/** Page object for /login. */
export class LoginPage {
  readonly page: Page
  readonly heading: Locator
  readonly emailInput: Locator
  readonly passwordInput: Locator
  readonly loginButton: Locator
  readonly errorAlert: Locator
  readonly forgotPasswordLink: Locator
  readonly createAccountLink: Locator

  constructor(page: Page) {
    this.page = page
    this.heading = page.getByRole('heading', { name: 'Log in to CodeAudit' })
    this.emailInput = page.getByLabel('Email')
    this.passwordInput = page.getByLabel('Password')
    this.loginButton = page.getByRole('button', { name: 'Log In' })
    this.errorAlert = page.getByRole('alert')
    this.forgotPasswordLink = page.getByRole('link', { name: 'Forgot password?' })
    this.createAccountLink = page.getByRole('link', { name: 'Create an account' })
  }

  async goto() {
    await this.page.goto('/login')
    await expect(this.heading).toBeVisible()
  }

  async login(email: string, password: string) {
    await this.emailInput.fill(email)
    await this.passwordInput.fill(password)
    await this.loginButton.click()
  }
}
