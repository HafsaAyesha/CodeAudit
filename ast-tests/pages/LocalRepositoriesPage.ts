import { expect, type Locator, type Page } from '@playwright/test'

/** Page object for Profile and Settings > Local Repositories (ZIP uploads). */
export class LocalRepositoriesPage {
  readonly page: Page
  readonly tab: Locator
  readonly zipInput: Locator
  readonly nameInput: Locator
  readonly uploadButton: Locator
  readonly successMessage: Locator
  readonly errorAlert: Locator
  readonly emptyMessage: Locator

  constructor(page: Page) {
    this.page = page
    this.tab = page.getByRole('tab', { name: 'Local Repositories' })
    this.zipInput = page.getByTestId('zip-input')
    this.nameInput = page.getByLabel('Repository name')
    this.uploadButton = page.getByRole('button', { name: 'Upload', exact: true })
    this.successMessage = page.getByText('Repository uploaded.')
    this.errorAlert = page.getByRole('alert')
    this.emptyMessage = page.getByText('No local repositories yet.')
  }

  async goto() {
    await this.page.goto('/settings/local-repositories')
    await expect(this.tab).toHaveClass(/active/)
  }

  async upload(zipPath: string, name?: string) {
    await this.zipInput.setInputFiles(zipPath)
    if (name) await this.nameInput.fill(name)
    await this.uploadButton.click()
  }

  /** The table row of one repository. */
  row(name: string): Locator {
    return this.page.getByRole('row').filter({ has: this.page.getByRole('button', { name }) })
  }
}
