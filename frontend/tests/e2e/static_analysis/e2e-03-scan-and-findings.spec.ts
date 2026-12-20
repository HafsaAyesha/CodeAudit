import { expect, test } from '@playwright/test'
import { currentScan, findingsViaApi, SCAN_TIMEOUT } from '../support/api.ts'
import { EXPECTED, fixture } from '../support/fixtures.ts'
import { findingRow, loginViaUi, projectNav, registerViaUi } from '../support/ui.ts'
import { uniqueUser } from '../support/users.ts'

// E2E-03 (core): upload -> create project -> real full scan in the worker -> dashboard -> findings.
test('E2E-03 a project is created, scanned by the real analysers and its findings are shown', async ({ page }) => {
  test.setTimeout(SCAN_TIMEOUT + 60_000)
  const user = uniqueUser('scan')
  await registerViaUi(page, user)
  await loginViaUi(page, user)

  let projectId = 0

  await test.step('upload the sample repository and create a local project from it', async () => {
    await page.goto('/settings/local-repositories')
    await page.getByTestId('zip-input').setInputFiles(fixture('sample-repo-v1.zip'))
    await page.getByLabel('Repository name').fill('scan-sample')
    await page.getByRole('button', { name: 'Upload', exact: true }).click()
    await expect(page.getByText('Repository uploaded.')).toBeVisible()

    const row = page.getByRole('row').filter({ has: page.getByRole('button', { name: 'scan-sample' }) })
    await row.getByRole('link', { name: 'Create Project' }).click()
    await expect(page.getByRole('heading', { name: 'Create Project' })).toBeVisible()
    await expect(page.getByRole('combobox', { name: 'Local repository' })).toHaveValue(/\d+/) // preselected
    await page.getByLabel('Project name').fill('E2E scan project')
    await page.getByRole('button', { name: 'Create Project' }).click()

    await expect(page).toHaveURL(/\/projects\/\d+$/)
    projectId = Number(new URL(page.url()).pathname.split('/').pop())
    await expect(page.getByText('No scans yet')).toBeVisible()
  })

  await test.step('start a full scan with the default analysers', async () => {
    await page.getByRole('button', { name: 'Start Scan' }).first().click()
    const dialog = page.getByRole('dialog')
    await expect(dialog.getByRole('checkbox', { name: /Static Analysis/ })).toBeChecked()
    await expect(dialog.getByRole('checkbox', { name: /ML Classifier/ })).toBeDisabled()
    await expect(dialog.getByText(/No trained model is installed/)).toBeVisible()
    await dialog.getByRole('button', { name: 'Start Scan' }).click()
    await expect(page.getByRole('heading', { name: /Scan #1 · Full/ })).toBeVisible()
  })

  await test.step('the real scan runs in the worker and completes', async () => {
    await expect(page.getByText('Completed', { exact: true }).first()).toBeVisible({ timeout: SCAN_TIMEOUT })
    expect(await currentScan(page, projectId)).toMatchObject({ scan_number: 1, status: 'COMPLETED' })
  })

  await test.step('the dashboard shows the completed scan and its Open counts', async () => {
    await projectNav(page, 'Dashboard').click()
    await expect(page.getByText('Scan #1', { exact: true })).toBeVisible()
    await expect(page.getByRole('link', { name: '1 open critical findings' })).toBeVisible()
    await expect(page.getByRole('link', { name: '5 open low findings' })).toBeVisible()
    await expect(page.getByText('Scan #1 is the first completed scan')).toBeVisible()
  })

  await test.step('Findings lists CA-SEC-001 at app/a.py:2', async () => {
    await page.getByRole('link', { name: 'View Findings' }).click()
    await expect(page.getByRole('heading', { name: 'Findings' })).toBeVisible()
    const row = findingRow(page, EXPECTED.unsafeEval.rule, EXPECTED.unsafeEval.location)
    await expect(row).toHaveCount(1)
    await expect(row).toContainText(EXPECTED.unsafeEval.name)
    await expect(row).toContainText('CRITICAL')
    await expect(row).toContainText('Open')
    await expect(findingRow(page, EXPECTED.bareExcept.rule, EXPECTED.bareExcept.location)).toHaveCount(1)
    await expect(page.getByText('Showing 6 of 6 findings in Scan #1.')).toBeVisible()
  })

  await test.step('the finding details show the message and the highlighted code line', async () => {
    await findingRow(page, EXPECTED.unsafeEval.rule, EXPECTED.unsafeEval.location).getByText(EXPECTED.unsafeEval.name).click()
    const drawer = page.getByRole('dialog', { name: 'Finding details' })
    await expect(drawer.getByRole('heading', { name: EXPECTED.unsafeEval.name })).toBeVisible()
    await expect(drawer.getByText('eval() runs code built from a non-constant value.')).toBeVisible()
    const highlighted = drawer.getByLabel('Code excerpt').locator('.ln.hl')
    await expect(highlighted).toHaveCount(1)
    await expect(highlighted).toContainText('2')
    await expect(highlighted).toContainText('return eval(x)')
  })

  await test.step('the backend reports the same finding for scan 1', async () => {
    const page1 = await findingsViaApi(page, projectId)
    expect(page1.scan.scan_number).toBe(1)
    expect(page1.items).toEqual(
      expect.arrayContaining([
        expect.objectContaining({ rule_id: 'CA-SEC-001', file_path: 'app/a.py', line_start: 2, status: 'OPEN' }),
      ]),
    )
  })
})
