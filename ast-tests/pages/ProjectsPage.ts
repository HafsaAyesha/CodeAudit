import { expect, type Locator, type Page } from '@playwright/test'

/** Page object for /projects (the project list). */
export class ProjectsPage {
  readonly page: Page
  readonly heading: Locator
  readonly newProjectButton: Locator
  readonly emptyState: Locator
  readonly projectCards: Locator

  constructor(page: Page) {
    this.page = page
    this.heading = page.getByRole('heading', { name: 'Projects', exact: true })
    this.newProjectButton = page.getByRole('link', { name: '+ New Project' })
    this.emptyState = page.getByText('You have no projects yet')
    this.projectCards = page.locator('.card.project-card') // CSS selector
  }

  async goto() {
    await this.page.goto('/projects')
    await expect(this.heading).toBeVisible()
  }

  /** One project's card, found with XPath by the project name in its title link. */
  card(name: string): Locator {
    return this.page.locator(`xpath=//div[contains(@class,"project-card")][.//a[normalize-space()="${name}"]]`)
  }

  async openProject(name: string) {
    await this.card(name).getByRole('button', { name: 'Open' }).click()
  }

  async deleteProject(name: string) {
    const card = this.card(name)
    await card.getByRole('button', { name: 'Delete' }).click()
    // The Delete button asks to confirm inside the card.
    await card.getByRole('button', { name: 'Delete' }).last().click()
  }
}
