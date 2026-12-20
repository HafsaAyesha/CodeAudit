import { expect, test } from '@playwright/test'
import { readFileSync } from 'node:fs'
import { findingsViaApi, projectWithCompletedScan } from '../support/api.ts'
import { EXPECTED } from '../support/fixtures.ts'
import { findingRow } from '../support/ui.ts'

// OUTSIDE THE 30% SCOPE: finding triage (Ignore/Reopen) and CSV export belong to Modules 3 and 13,
// not to M1, M5, M6 or M8. Kept and still run; tagged @outside-30-scope so a run limited to the
// four modules can leave it out with --grep-invert @outside-30-scope.
// E2E-04: setup (user, project, completed scan) goes through the real API; triage and export are UI.
test('E2E-04 a finding is ignored, found under the Ignored filter, reopened, and exported as CSV', { tag: '@outside-30-scope' }, async ({ page }) => {
  test.setTimeout(240_000)
  const { projectId } = await projectWithCompletedScan(page, 'triage')
  const { rule, location, name } = EXPECTED.unsafeEval
  const status = page.getByRole('combobox', { name: 'Status' })

  await page.goto(`/projects/${projectId}/findings`)
  await expect(page.getByRole('heading', { name: 'Findings' })).toBeVisible()
  await expect(status).toHaveValue('OPEN') // Open is the default filter
  await expect(page.getByText('Showing 6 of 6 findings in Scan #1.')).toBeVisible()

  await test.step('ignore CA-SEC-001: it leaves the Open list', async () => {
    await findingRow(page, rule, location).getByRole('button', { name: 'Ignore', exact: true }).click()
    await expect(page.getByText('1 finding ignored.')).toBeVisible()
    await expect(findingRow(page, rule, location)).toHaveCount(0)
    // The total counts every finding of the scan; the first number is what the filter shows.
    await expect(page.getByText('Showing 5 of 6 findings in Scan #1.')).toBeVisible()
  })

  await test.step('the Ignored filter shows it as Ignored', async () => {
    await status.selectOption('IGNORED')
    await expect(page).toHaveURL(/status=IGNORED/)
    const row = findingRow(page, rule, location)
    await expect(row).toHaveCount(1)
    await expect(row).toContainText('Ignored')
    await expect(page.getByText('Showing 1 of 6 findings in Scan #1.')).toBeVisible()
    const ignored = await findingsViaApi(page, projectId, { status: 'IGNORED' })
    expect(ignored.items.map((f) => [f.rule_id, f.file_path, f.line_start])).toEqual([[rule, 'app/a.py', 2]])
  })

  await test.step('reopen it: it is back in the Open list', async () => {
    await findingRow(page, rule, location).getByRole('button', { name: 'Reopen', exact: true }).click()
    await expect(page.getByText('1 finding reopened.')).toBeVisible()
    await expect(findingRow(page, rule, location)).toHaveCount(0)
    await status.selectOption('OPEN')
    await expect(findingRow(page, rule, location)).toContainText('Open')
    await expect(page.getByText('Showing 6 of 6 findings in Scan #1.')).toBeVisible()
    expect((await findingsViaApi(page, projectId, { status: 'IGNORED' })).items).toEqual([])
    const open = await findingsViaApi(page, projectId, { status: 'OPEN' })
    expect(open.items).toEqual(expect.arrayContaining([expect.objectContaining({ rule_id: rule, status: 'OPEN' })]))
  })

  await test.step('export the Open findings as CSV and read the downloaded file', async () => {
    await page.getByRole('button', { name: /Export/ }).click()
    const menu = page.getByRole('dialog', { name: 'Export' })
    await menu.getByRole('radio', { name: 'Findings (current filters)' }).check()
    await menu.getByRole('radio', { name: 'CSV' }).check()
    const [download] = await Promise.all([page.waitForEvent('download'), menu.getByRole('button', { name: 'Download' }).click()])
    expect(download.suggestedFilename()).toMatch(/\.csv$/)
    const csv = readFileSync(await download.path(), 'utf8')
    const lines = csv.trim().split(/\r?\n/)
    expect(lines).toHaveLength(1 + 6) // header + the 6 Open findings
    const evalLine = lines.find((l) => l.includes(rule))
    expect(evalLine, csv).toBeDefined()
    expect(evalLine).toContain('app/a.py')
    expect(evalLine).toContain(name)
    expect(evalLine).toContain('OPEN')
    expect(csv).toContain(EXPECTED.bareExcept.rule)
  })
})
