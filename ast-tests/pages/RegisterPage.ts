import { expect, type Locator, type Page } from '@playwright/test'
import { verificationCode } from '../helpers/email.ts'
import type { User } from '../helpers/users.ts'

/** Page object for /register and the /verify-email step that follows it. */
export class RegisterPage {
  readonly page: Page
  readonly heading: Locator
  readonly fullNameInput: Locator
  readonly emailInput: Locator
  readonly passwordInput: Locator
  readonly confirmPasswordInput: Locator
  readonly createAccountButton: Locator
  readonly codeInput: Locator
  readonly verifyButton: Locator

  constructor(page: Page) {
    this.page = page
    this.heading = page.getByRole('heading', { name: 'Create your CodeAudit account' })
    this.fullNameInput = page.getByLabel('Full Name')
    this.emailInput = page.getByLabel('Email')
    this.passwordInput = page.getByLabel('Password', { exact: true })
    this.confirmPasswordInput = page.getByLabel('Confirm Password')
    this.createAccountButton = page.getByRole('button', { name: 'Create Account' })
    this.codeInput = page.getByLabel('Verification Code')
    this.verifyButton = page.getByRole('button', { name: 'Verify Email' })
  }

  async goto() {
    await this.page.goto('/register')
    await expect(this.heading).toBeVisible()
  }

  async fillForm(fullName: string, email: string, password: string, confirmPassword = password) {
    await this.fullNameInput.fill(fullName)
    await this.emailInput.fill(email)
    await this.passwordInput.fill(password)
    await this.confirmPasswordInput.fill(confirmPassword)
  }

  /** Fills the form, submits it, then enters the emailed code. Ends on /login. */
  async register(user: User) {
    await this.fillForm(user.fullName, user.email, user.password)
    await this.createAccountButton.click()
    await this.page.waitForURL('**/verify-email')
    await this.codeInput.fill(await verificationCode(user.email))
    await this.verifyButton.click()
    await this.page.waitForURL('**/login')
  }

  /** The red error text under a field, found with XPath: the next sibling after the input. */
  fieldError(label: string): Locator {
    return this.page.locator(`xpath=//label[normalize-space()="${label}"]/following-sibling::*[contains(@class,"err-t")]`)
  }
}
