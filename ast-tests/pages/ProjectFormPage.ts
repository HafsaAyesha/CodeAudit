import { expect, type Locator, type Page } from '@playwright/test'

/** Page object for /projects/new and /projects/:id/edit. */
export class ProjectFormPage {
  readonly page: Page
  readonly heading: Locator
  readonly nameInput: Locator
  readonly localSourceRadio: Locator
  readonly localRepositorySelect: Locator
  readonly submitButton: Locator

  constructor(page: Page) {
    this.page = page
    this.heading = page.getByRole('heading', { name: 'Create Project' })
    this.nameInput = page.getByLabel('Project name')
    this.localSourceRadio = page.getByRole('radio', { name: /Local repository/ })
    this.localRepositorySelect = page.getByRole('combobox', { name: 'Local repository' })
    this.submitButton = page.getByRole('button', { name: 'Create Project' })
  }

  async goto() {
    await this.page.goto('/projects/new')
    await expect(this.heading).toBeVisible()
  }

  /** Creates a project from an uploaded repository and returns the new project's id. */
  async createLocalProject(name: string, repositoryName: string): Promise<number> {
    await this.nameInput.fill(name)
    await this.localSourceRadio.check()
    // Options read like "my-repo (v1, 1 KB)", so pick the one that starts with the repository name.
    const option = this.localRepositorySelect.locator('option', { hasText: `${repositoryName} (` })
    await this.localRepositorySelect.selectOption((await option.getAttribute('value')) ?? '')
    await this.submitButton.click()
    await this.page.waitForURL(/\/projects\/\d+$/)
    return Number(new URL(this.page.url()).pathname.split('/').pop())
  }
}
