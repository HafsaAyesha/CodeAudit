import { expect, test } from '@playwright/test'
import { findingsViaApi, projectWithCompletedScan, SCAN_TIMEOUT } from '../support/api.ts'
import { EXPECTED, fixture } from '../support/fixtures.ts'
import { findingRow, projectNav, startFullScanViaUi } from '../support/ui.ts'

// E2E-05: setup (user, v1 repository, project, completed scan 1) through the real API; the version
// upload, the rescan and the comparison are UI. v2 replaces eval(x) with int(x) in app/a.py only.
test('E2E-05 a new repository version fixes CA-SEC-001 and the rescan marks it Fixed', async ({ page }) => {
  test.setTimeout(2 * SCAN_TIMEOUT + 60_000)
  const label = 'version'
  const { projectId } = await projectWithCompletedScan(page, label)
  const fixed = EXPECTED.unsafeEval
  const stillOpen = EXPECTED.bareExcept

  await test.step('upload version 2 of the linked repository', async () => {
    await page.goto('/settings/local-repositories')
    const row = page.getByRole('row').filter({ has: page.getByRole('button', { name: `${label}-repo` }) })
    await expect(row.getByRole('cell').nth(1)).toHaveText('v1')
    await expect(row.getByRole('cell').nth(5)).toHaveText(`${label}-project`)
    const [chooser] = await Promise.all([
      page.waitForEvent('filechooser'),
      row.getByRole('button', { name: 'Upload New Version' }).click(),
    ])
    await chooser.setFiles(fixture('sample-repo-v2.zip'))
    await expect(row.getByRole('cell').nth(1)).toHaveText('v2')
    const repos = (await (await page.request.get('/api/local-repositories')).json()) as { latest_version: number }[]
    expect(repos.map((r) => r.latest_version)).toEqual([2])
  })

  await test.step('rescan the project from the UI', async () => {
    await page.goto(`/projects/${projectId}`)
    await startFullScanViaUi(page, 2, SCAN_TIMEOUT)
  })

  await test.step('the dashboard compares scan 2 with scan 1: one fixed, none new', async () => {
    await projectNav(page, 'Dashboard').click()
    await expect(page.getByText('Scan #2 compared with Scan #1 (Full)')).toBeVisible()
    await expect(page.getByText('+0', { exact: true })).toBeVisible()
    await expect(page.getByText('−1', { exact: true })).toBeVisible()
  })

  await test.step('Findings: CA-SEC-001 is Fixed, CA-REL-001 is still Open', async () => {
    await projectNav(page, 'Findings').click()
    await expect(page.getByText(/findings in Scan #2\./)).toBeVisible()
    await expect(findingRow(page, fixed.rule, fixed.location)).toHaveCount(0) // not in the Open list
    await expect(findingRow(page, stillOpen.rule, stillOpen.location)).toContainText('Open')

    await page.getByRole('combobox', { name: 'Status' }).selectOption('FIXED')
    const row = findingRow(page, fixed.rule, fixed.location)
    await expect(row).toHaveCount(1)
    await expect(row).toContainText('Fixed')
    await expect(findingRow(page, stillOpen.rule, stillOpen.location)).toHaveCount(0)
  })

  await test.step('the backend agrees', async () => {
    const all = await findingsViaApi(page, projectId, { status: 'FIXED' })
    expect(all.scan.scan_number).toBe(2)
    expect(all.items).toEqual([
      expect.objectContaining({ rule_id: fixed.rule, file_path: 'app/a.py', line_start: 2, status: 'FIXED', fixed_in_scan_number: 2 }),
    ])
    const open = await findingsViaApi(page, projectId, { status: 'OPEN' })
    expect(open.items.map((f) => f.rule_id)).not.toContain(fixed.rule)
    expect(open.items).toEqual(
      expect.arrayContaining([expect.objectContaining({ rule_id: stillOpen.rule, file_path: 'app/b.py', line_start: 4 })]),
    )
  })
})
