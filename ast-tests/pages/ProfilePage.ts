import { expect, type Locator, type Page } from '@playwright/test'

/** Page object for Profile and Settings > Profile. */
export class ProfilePage {
  readonly page: Page
  readonly tab: Locator
  readonly fullNameInput: Locator
  readonly saveProfileButton: Locator
  readonly savedMessage: Locator

  constructor(page: Page) {
    this.page = page
    this.tab = page.getByRole('tab', { name: 'Profile' })
    this.fullNameInput = page.getByLabel('Full Name')
    this.saveProfileButton = page.getByRole('button', { name: 'Save Changes' })
    this.savedMessage = page.getByText('Profile updated.')
  }

  async goto() {
    await this.page.goto('/settings/profile')
    await expect(this.fullNameInput).toBeVisible()
  }

  async changeName(name: string) {
    await this.fullNameInput.fill(name)
    await this.saveProfileButton.click()
  }
}
