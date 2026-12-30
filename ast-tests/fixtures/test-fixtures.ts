import { test as base, expect } from '@playwright/test'
import { resolve } from 'node:path'
import { createProject, runFullScan, uploadRepository } from '../helpers/api.ts'
import { DashboardPage } from '../pages/DashboardPage.ts'
import { FindingsPage } from '../pages/FindingsPage.ts'
import { LocalRepositoriesPage } from '../pages/LocalRepositoriesPage.ts'
import { LoginPage } from '../pages/LoginPage.ts'
import { ProfilePage } from '../pages/ProfilePage.ts'
import { ProjectFormPage } from '../pages/ProjectFormPage.ts'
import { ProjectsPage } from '../pages/ProjectsPage.ts'
import { RegisterPage } from '../pages/RegisterPage.ts'
import { Sidebar } from '../pages/Sidebar.ts'

/** Path of a file in test-data/. */
export function testData(file: string) {
  return resolve(import.meta.dirname, '../test-data', file)
}

type Fixtures = {
  // One fixture per page object, so a test just asks for the page it needs.
  loginPage: LoginPage
  registerPage: RegisterPage
  projectsPage: ProjectsPage
  projectFormPage: ProjectFormPage
  localReposPage: LocalRepositoriesPage
  dashboardPage: DashboardPage
  findingsPage: FindingsPage
  profilePage: ProfilePage
  sidebar: Sidebar
  // A fresh project (uploaded repository + project) owned by the logged-in user.
  // It is deleted again after the test.
  project: { id: number; name: string; repositoryName: string }
  // The same, plus one completed full scan, so the project has findings.
  scannedProject: { id: number; name: string; repositoryName: string }
}

export const test = base.extend<Fixtures>({
  loginPage: async ({ page }, use) => use(new LoginPage(page)),
  registerPage: async ({ page }, use) => use(new RegisterPage(page)),
  projectsPage: async ({ page }, use) => use(new ProjectsPage(page)),
  projectFormPage: async ({ page }, use) => use(new ProjectFormPage(page)),
  localReposPage: async ({ page }, use) => use(new LocalRepositoriesPage(page)),
  dashboardPage: async ({ page }, use) => use(new DashboardPage(page)),
  findingsPage: async ({ page }, use) => use(new FindingsPage(page)),
  profilePage: async ({ page }, use) => use(new ProfilePage(page)),
  sidebar: async ({ page }, use) => use(new Sidebar(page)),

  project: async ({ page }, use) => {
    // page.request shares the logged-in session cookie of the page.
    const suffix = `${Date.now()}`
    const repositoryName = `repo-${suffix}`
    const repo = await uploadRepository(page.request, repositoryName, testData('repositories/sample-repo-v1.zip'))
    const project = await createProject(page.request, `Project ${suffix}`, repo.id)
    await use({ id: project.id, name: project.name, repositoryName })
    // Teardown: remove what the fixture created.
    await page.request.delete(`/api/projects/${project.id}`)
    await page.request.delete(`/api/local-repositories/${repo.id}`)
  },

  scannedProject: async ({ page, project }, use) => {
    await runFullScan(page.request, project.id)
    await use(project)
  },
})

/** What a scan of sample-repo-v1.zip finds (app/a.py uses eval, app/b.py a bare except). */
export const EXPECTED = {
  unsafeEval: { rule: 'CA-SEC-001', name: 'Unsafe code execution', location: 'app/a.py:2' },
  bareExcept: { rule: 'CA-REL-001', name: 'Bare except', location: 'app/b.py:4' },
}

export { expect }
