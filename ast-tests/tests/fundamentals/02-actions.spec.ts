import { EXPECTED, expect, test, testData } from '../../fixtures/test-fixtures.ts'

// Actions: the different ways a user interacts with CodeAudit.
test.describe('Actions', { tag: '@regression' }, () => {
  test.describe('signed out', () => {
    test.use({ storageState: { cookies: [], origins: [] } })

    test('TC-ACT-01: fill, clear, type key by key and press keys in the login form', async ({ page }) => {
      await page.goto('/login')
      const email = page.getByLabel('Email')
      await email.fill('first@example.com') // fill
      await email.clear() // clear
      await email.pressSequentially('typed@example.com') // type key by key
      await expect(email).toHaveValue('typed@example.com')
      await email.press('Tab') // keyboard: Tab goes to the "Forgot password?" link first
      await expect(page.getByRole('link', { name: 'Forgot password?' })).toBeFocused()
      await page.keyboard.press('Tab') // then to the password field
      await expect(page.getByLabel('Password')).toBeFocused()
      await page.keyboard.type('secret123')
      await page.keyboard.press('Enter') // submit with Enter
      await expect(page.getByRole('alert')).toHaveText('Invalid email or password.')
    })
  })

  test('TC-ACT-02: click, hover, check a radio, select an option and upload a file', async ({
    page,
    localReposPage,
    projectFormPage,
  }) => {
    const repoName = `actions-${Date.now()}`

    await test.step('upload a ZIP with setInputFiles', async () => {
      await localReposPage.goto()
      await localReposPage.upload(testData('repositories/sample-repo-v1.zip'), repoName)
      await expect(localReposPage.successMessage).toBeVisible()
    })

    await test.step('hover over a sidebar link', async () => {
      await page.getByRole('link', { name: 'Projects' }).hover()
    })

    await test.step('check a radio and select an option in the project form', async () => {
      await projectFormPage.goto()
      await projectFormPage.nameInput.fill(`Actions ${repoName}`)
      await projectFormPage.localSourceRadio.check()
      await expect(projectFormPage.localSourceRadio).toBeChecked()
      const option = projectFormPage.localRepositorySelect.locator('option', { hasText: `${repoName} (` })
      await projectFormPage.localRepositorySelect.selectOption((await option.getAttribute('value')) ?? '')
      await expect(projectFormPage.submitButton).toBeEnabled()
      await projectFormPage.submitButton.click()
      await expect(page).toHaveURL(/\/projects\/\d+$/)
    })
  })

  test('TC-ACT-03: collapse and expand the sidebar with clicks', async ({ page, sidebar }) => {
    await page.goto('/projects')
    await sidebar.collapseButton.click()
    await expect(sidebar.expandButton).toBeVisible()
    await sidebar.expandButton.click()
    await expect(sidebar.collapseButton).toBeVisible()
  })

  test('TC-ACT-04: open a finding, close it with Escape, and filter with a dropdown', async ({ findingsPage, scannedProject }) => {
    await findingsPage.goto(scannedProject.id)
    await findingsPage.openDetails(EXPECTED.unsafeEval.rule, EXPECTED.unsafeEval.location)
    await expect(findingsPage.drawer).toBeVisible()
    await findingsPage.closeDetails() // keyboard Escape
    await expect(findingsPage.drawer).toBeHidden()

    await findingsPage.severityFilter.selectOption('CRITICAL')
    await expect(findingsPage.row(EXPECTED.unsafeEval.rule, EXPECTED.unsafeEval.location)).toBeVisible()
    await expect(findingsPage.row(EXPECTED.bareExcept.rule, EXPECTED.bareExcept.location)).toBeHidden()
  })
})
