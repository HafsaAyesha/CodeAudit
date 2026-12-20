import { expect, test } from '@playwright/test'
import { fixture } from '../support/fixtures.ts'
import { loginViaUi, registerViaUi } from '../support/ui.ts'
import { uniqueUser } from '../support/users.ts'

// E2E-02: a ZIP without Python is refused by the server with its reason; a valid ZIP is listed.
test('E2E-02 a ZIP without Python is rejected and a valid repository is uploaded and listed', async ({ page }) => {
  const user = uniqueUser('upload')
  await registerViaUi(page, user)
  await loginViaUi(page, user)

  await test.step('open Local Repositories from Profile and Settings', async () => {
    await page.getByRole('link', { name: 'Profile and Settings' }).click()
    await page.getByRole('tab', { name: 'Local Repositories' }).click()
    await expect(page).toHaveURL(/\/settings\/local-repositories$/)
    await expect(page.getByText('No local repositories yet.')).toBeVisible()
  })

  await test.step('a ZIP with no Python files is rejected with the reason and nothing is stored', async () => {
    await page.getByTestId('zip-input').setInputFiles(fixture('no-python.zip'))
    await expect(page.getByLabel('Repository name')).toHaveValue('no-python')
    await page.getByRole('button', { name: 'Upload', exact: true }).click()
    await expect(page.getByRole('alert')).toHaveText('This archive contains no Python files.')
    await expect(page.getByText('Repository uploaded.')).toHaveCount(0)
    await expect(page.getByText('No local repositories yet.')).toBeVisible()
    const list = await page.request.get('/api/local-repositories')
    expect(await list.json()).toEqual([])
  })

  await test.step('a valid ZIP is uploaded and listed with its details', async () => {
    await page.getByTestId('zip-input').setInputFiles(fixture('sample-repo-v1.zip'))
    await page.getByLabel('Repository name').fill('e2e-sample')
    await page.getByRole('button', { name: 'Upload', exact: true }).click()
    await expect(page.getByText('Repository uploaded.')).toBeVisible()

    const row = page.getByRole('row').filter({ has: page.getByRole('button', { name: 'e2e-sample' }) })
    await expect(row).toHaveCount(1)
    const cells = row.getByRole('cell')
    await expect(cells.nth(1)).toHaveText('v1') // current version
    await expect(cells.nth(4)).toHaveText('2') // Python files
    await expect(cells.nth(5)).toHaveText('Not linked')
    await expect(row.getByRole('link', { name: 'Create Project' })).toBeVisible()
  })

  await test.step('the backend stored exactly one repository, version 1, with 2 Python files', async () => {
    const repos = await (await page.request.get('/api/local-repositories')).json()
    expect(repos).toHaveLength(1)
    expect(repos[0]).toMatchObject({
      name: 'e2e-sample',
      latest_version: 1,
      linked_project: null,
      current: { version_number: 1, python_file_count: 2 },
    })
  })
})
