import { type Locator, type Page } from '@playwright/test'

/** Page object for a project's Findings page and its details drawer. */
export class FindingsPage {
  readonly page: Page
  readonly heading: Locator
  readonly statusFilter: Locator
  readonly severityFilter: Locator
  readonly summary: Locator
  readonly drawer: Locator

  constructor(page: Page) {
    this.page = page
    this.heading = page.getByRole('heading', { name: 'Findings' })
    this.statusFilter = page.getByRole('combobox', { name: 'Status' })
    this.severityFilter = page.getByRole('combobox', { name: 'Severity' })
    this.summary = page.getByText(/^Showing \d+ of \d+ findings/)
    this.drawer = page.getByRole('dialog', { name: 'Finding details' })
  }

  async goto(projectId: number) {
    await this.page.goto(`/projects/${projectId}/findings`)
  }

  /** A row of the findings table, by rule id and location text (file:line). */
  row(rule: string, location: string): Locator {
    return this.page.getByRole('row').filter({ hasText: rule }).filter({ hasText: location })
  }

  async openDetails(rule: string, location: string) {
    await this.row(rule, location).getByText(rule).click()
  }

  async closeDetails() {
    await this.page.keyboard.press('Escape')
  }
}
