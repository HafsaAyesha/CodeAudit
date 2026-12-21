import { type Locator, type Page } from '@playwright/test'

/** Page object for a project's Dashboard (/projects/:id). */
export class DashboardPage {
  readonly page: Page
  readonly noScansMessage: Locator
  readonly startScanButton: Locator
  readonly scanDialog: Locator
  readonly viewFindingsLink: Locator

  constructor(page: Page) {
    this.page = page
    this.noScansMessage = page.getByRole('heading', { name: 'No scans yet' })
    this.startScanButton = page.getByRole('button', { name: 'Start Scan' }).first()
    this.scanDialog = page.getByRole('dialog')
    this.viewFindingsLink = page.getByRole('link', { name: 'View Findings' })
  }

  async goto(projectId: number) {
    await this.page.goto(`/projects/${projectId}`)
  }

  /** Starts a full scan with the default analysers and waits until it is Completed. */
  async startFullScan(scanNumber: number) {
    await this.startScanButton.click()
    await this.scanDialog.getByRole('button', { name: 'Start Scan' }).click()
    await this.page.getByRole('heading', { name: new RegExp(`Scan #${scanNumber} · Full`) }).waitFor()
    await this.page.getByText('Completed', { exact: true }).first().waitFor({ timeout: 150_000 })
  }

  openFindingsCount(severity: 'critical' | 'high' | 'medium' | 'low', count: number): Locator {
    return this.page.getByRole('link', { name: `${count} open ${severity} findings` })
  }
}
