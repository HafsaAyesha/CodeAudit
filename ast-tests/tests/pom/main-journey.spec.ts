import { EXPECTED, expect, test, testData } from '../../fixtures/test-fixtures.ts'

// Page Object Model: the whole main journey of CodeAudit, written only with page objects.
// The test says WHAT the user does; the page classes in pages/ know HOW (locators and steps).
test.describe('Main journey with page objects', { tag: ['@regression', '@e2e'] }, () => {
  test('TC-POM-01: upload a repository, create a project, scan it and read a finding', async ({
    page,
    localReposPage,
    projectFormPage,
    dashboardPage,
    findingsPage,
    projectsPage,
    sidebar,
  }) => {
    test.setTimeout(240_000)
    const repoName = `pom-${Date.now()}`
    const projectName = `POM project ${Date.now()}`

    await test.step('upload the sample repository', async () => {
      await localReposPage.goto()
      await localReposPage.upload(testData('repositories/sample-repo-v1.zip'), repoName)
      await expect(localReposPage.successMessage).toBeVisible()
      await expect(localReposPage.row(repoName)).toBeVisible()
    })

    await test.step('create a project from it', async () => {
      await projectFormPage.goto()
      await projectFormPage.createLocalProject(projectName, repoName)
      await expect(dashboardPage.noScansMessage).toBeVisible()
    })

    await test.step('run a full scan', async () => {
      await dashboardPage.startFullScan(1)
    })

    await test.step('the dashboard shows the open findings', async () => {
      await sidebar.projectLink('Dashboard').click()
      await expect(dashboardPage.openFindingsCount('critical', 1)).toBeVisible()
      await expect(dashboardPage.openFindingsCount('low', 1)).toBeVisible()
    })

    await test.step('the findings page lists both findings', async () => {
      await dashboardPage.viewFindingsLink.click()
      await expect(findingsPage.summary).toHaveText(/Showing 2 of 2 findings/)
      await expect(findingsPage.row(EXPECTED.unsafeEval.rule, EXPECTED.unsafeEval.location)).toBeVisible()
      await expect(findingsPage.row(EXPECTED.bareExcept.rule, EXPECTED.bareExcept.location)).toBeVisible()
    })

    await test.step('the details drawer explains the eval() finding', async () => {
      await findingsPage.openDetails(EXPECTED.unsafeEval.rule, EXPECTED.unsafeEval.location)
      await expect(findingsPage.drawer.getByRole('heading', { name: EXPECTED.unsafeEval.name })).toBeVisible()
      await expect(findingsPage.drawer).toContainText('return eval(x)')
      await findingsPage.closeDetails()
      await expect(findingsPage.drawer).toBeHidden()
    })

    await test.step('delete the project from the projects list', async () => {
      await projectsPage.goto()
      await projectsPage.deleteProject(projectName)
      await expect(projectsPage.card(projectName)).toHaveCount(0)
    })
  })
})
