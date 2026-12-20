import { expect, test } from '@playwright/test'
import { findingsViaApi, projectWithCompletedScan, SCAN_TIMEOUT } from '../support/api.ts'
import { EXPECTED } from '../support/fixtures.ts'
import { projectNav, startFullScanViaUi } from '../support/ui.ts'

// E2E-06: setup (user, project, completed scan 1 that reports CA-SEC-001) through the real API;
// the rule change and the rescan are UI.
test('E2E-06 disabling CA-SEC-001 in project settings stops the next scan from reporting it', async ({ page }) => {
  test.setTimeout(2 * SCAN_TIMEOUT + 60_000)
  const { projectId } = await projectWithCompletedScan(page, 'rules')
  const disabled = EXPECTED.unsafeEval
  const kept = EXPECTED.bareExcept

  const before = await findingsViaApi(page, projectId)
  expect(before.items.map((f) => f.rule_id)).toContain(disabled.rule)

  await test.step('turn CA-SEC-001 off under Settings > Analysis Rules and save', async () => {
    await page.goto(`/projects/${projectId}`)
    await projectNav(page, 'Settings').click()
    await page.getByRole('tab', { name: 'Analysis Rules' }).click()
    const toggle = page.getByRole('checkbox', { name: `${disabled.rule} enabled` })
    await expect(toggle).toBeChecked()
    await toggle.uncheck()
    await page.getByRole('button', { name: 'Save', exact: true }).click()
    await expect(page.getByText('Saved. Applies from the next scan.')).toBeVisible()

    await page.reload()
    await page.getByRole('tab', { name: 'Analysis Rules' }).click()
    await expect(page.getByRole('checkbox', { name: `${disabled.rule} enabled` })).not.toBeChecked()
    await expect(page.getByRole('checkbox', { name: `${kept.rule} enabled` })).toBeChecked()
  })

  await test.step('rescan from the UI', async () => {
    await startFullScanViaUi(page, 2, SCAN_TIMEOUT)
  })

  await test.step('scan 2 has no CA-SEC-001 finding; the other findings remain', async () => {
    await projectNav(page, 'Findings').click()
    await page.getByRole('combobox', { name: 'Status' }).selectOption('')
    await expect(page.getByText('Showing 5 of 5 findings in Scan #2.')).toBeVisible()
    await expect(page.getByRole('row').filter({ hasText: disabled.rule })).toHaveCount(0)
    await expect(page.getByRole('row').filter({ hasText: kept.rule }).filter({ hasText: kept.location })).toContainText('Open')
  })

  await test.step('the backend has the rule disabled and no CA-SEC-001 in scan 2', async () => {
    const settings = (await (await page.request.get(`/api/projects/${projectId}/settings`)).json()) as {
      rule_settings: Record<string, { enabled?: boolean }>
    }
    expect(settings.rule_settings[disabled.rule]).toMatchObject({ enabled: false })
    const after = await findingsViaApi(page, projectId, { scan: 2 })
    expect(after.scan.scan_number).toBe(2)
    expect(after.items.map((f) => f.rule_id)).not.toContain(disabled.rule)
    expect(after.items).toEqual(expect.arrayContaining([expect.objectContaining({ rule_id: kept.rule, file_path: 'app/b.py' })]))
  })
})
