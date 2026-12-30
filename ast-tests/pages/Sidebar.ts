import { type Locator, type Page } from '@playwright/test'

/** Component object for the left-hand sidebar shown on every signed-in page. */
export class Sidebar {
  readonly page: Page
  readonly root: Locator
  readonly projectsLink: Locator
  readonly settingsLink: Locator
  readonly collapseButton: Locator
  readonly expandButton: Locator
  readonly logoutButton: Locator
  readonly logoutDialog: Locator

  constructor(page: Page) {
    this.page = page
    this.root = page.locator('aside.side') // CSS selector
    this.projectsLink = this.root.getByRole('link', { name: 'Projects' })
    this.settingsLink = this.root.getByRole('link', { name: 'Profile and Settings' })
    this.collapseButton = page.getByRole('button', { name: 'Collapse sidebar' })
    this.expandButton = page.getByRole('button', { name: 'Expand sidebar' })
    this.logoutButton = page.getByRole('button', { name: 'Log Out' })
    this.logoutDialog = page.getByRole('alertdialog', { name: 'Log out of CodeAudit?' })
  }

  /** A project link (Dashboard, Findings, Scans, Settings), shown inside a project. */
  projectLink(name: 'Dashboard' | 'Findings' | 'Scans' | 'Settings'): Locator {
    return this.page.getByRole('navigation').getByRole('link', { name, exact: true })
  }

  async logout() {
    await this.logoutButton.click()
    await this.logoutDialog.getByRole('button', { name: 'Log Out' }).click()
  }
}
