import { expect, test } from '../../fixtures/test-fixtures.ts'

// Navigation: goto, links, back, forward, reload and redirects.
test.describe('Navigation', { tag: '@smoke' }, () => {
  test('TC-NAV-01: goto, back, forward and reload', async ({ page, sidebar }) => {
    await page.goto('/projects')
    await expect(page).toHaveURL(/\/projects$/)

    await sidebar.settingsLink.click() // follow a link
    await expect(page).toHaveURL(/\/settings\/profile$/) // /settings redirects to its first tab

    await page.goBack()
    await expect(page).toHaveURL(/\/projects$/)
    await page.goForward()
    await expect(page).toHaveURL(/\/settings\/profile$/)

    await page.reload()
    await expect(page.getByLabel('Full Name')).toBeVisible() // still signed in after a reload
  })

  test('TC-NAV-02: moving between the settings tabs', async ({ page }) => {
    await page.goto('/settings/profile')
    for (const [tab, path] of [
      ['GitHub', '/settings/github'],
      ['Local Repositories', '/settings/local-repositories'],
      ['Profile', '/settings/profile'],
    ]) {
      await page.getByRole('tab', { name: tab, exact: true }).click()
      await expect(page).toHaveURL(new RegExp(`${path}$`))
    }
  })

  test('TC-NAV-03: moving around inside a project', async ({ page, sidebar, project }) => {
    await page.goto(`/projects/${project.id}`)
    for (const [link, path] of [
      ['Findings', `/projects/${project.id}/findings`],
      ['Scans', `/projects/${project.id}/scans`],
      ['Settings', `/projects/${project.id}/settings`],
      ['Dashboard', `/projects/${project.id}`],
    ] as const) {
      await sidebar.projectLink(link).click()
      await expect(page).toHaveURL(new RegExp(`${path}$`))
    }
  })

  test('TC-NAV-04: the home page redirects to Projects and an unknown page shows Not Found', async ({ page }) => {
    await page.goto('/')
    await expect(page).toHaveURL(/\/projects$/)
    await page.goto('/this-page-does-not-exist')
    await expect(page.getByRole('heading', { name: 'Page not found' })).toBeVisible()
  })
})
