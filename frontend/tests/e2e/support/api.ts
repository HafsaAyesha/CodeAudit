import { expect, type APIRequestContext, type Page } from '@playwright/test'
import { readFileSync } from 'node:fs'
import { emailedCode } from './email.ts'
import { fixture } from './fixtures.ts'
import { uniqueUser } from './users.ts'

/**
 * Test SETUP through the real API (agreed for E2E-04 to E2E-06 only): the calls go through the
 * Vite proxy to the real backend with the page's own session cookie. Nothing is mocked; these
 * helpers only prepare the starting state so each test can exercise its own feature in the UI.
 */

export type ScanStatus = 'QUEUED' | 'RUNNING' | 'COMPLETED' | 'COMPLETED_WITH_WARNINGS' | 'FAILED'

export type Finding = {
  id: string
  rule_id: string
  file_path: string
  line_start: number | null
  status: 'OPEN' | 'IGNORED' | 'FIXED'
  fixed_in_scan_number: number | null
}

export const SCAN_ANALYSERS = ['STATIC', 'ARCHITECTURE', 'SE_STANDARDS']
/** A real scan of the small fixtures takes a few seconds; this leaves room for a slow machine. */
export const SCAN_TIMEOUT = 150_000

async function ok<T>(response: Awaited<ReturnType<APIRequestContext['get']>>): Promise<T> {
  expect(response.ok(), `${response.url()} answered ${response.status()}: ${await response.text()}`).toBe(true)
  return (await response.json()) as T
}

/** Registers and logs in a fresh user; the session cookie lands in the page's browser context. */
export async function signUpViaApi(page: Page, label: string) {
  const user = uniqueUser(label)
  const api = page.request
  await ok(
    await api.post('/api/auth/register', {
      data: { full_name: user.fullName, email: user.email, password: user.password, confirm_password: user.password },
    }),
  )
  // New accounts must enter the emailed code before they can log in (email verification).
  await ok(await api.post('/api/auth/verify-email', { data: { email: user.email, code: await emailedCode(user.email) } }))
  await ok(await api.post('/api/auth/login', { data: { email: user.email, password: user.password } }))
  return user
}

export async function uploadRepositoryViaApi(page: Page, name: string, zipFile: string): Promise<{ id: number }> {
  return ok(
    await page.request.post('/api/local-repositories', {
      multipart: {
        name,
        file: { name: zipFile, mimeType: 'application/zip', buffer: readFileSync(fixture(zipFile)) },
      },
    }),
  )
}

export async function createLocalProjectViaApi(page: Page, name: string, repositoryId: number): Promise<{ id: number }> {
  return ok(
    await page.request.post('/api/projects', {
      data: { name, source_type: 'LOCAL', local_repository_id: repositoryId },
    }),
  )
}

export async function currentScan(page: Page, projectId: number): Promise<{ scan_number: number; status: ScanStatus }> {
  return ok(await page.request.get(`/api/projects/${projectId}/scans/current`))
}

/** Waits, by polling the real API, until the project's current scan has finished. */
export async function waitForScanToFinish(page: Page, projectId: number, scanNumber: number) {
  await expect
    .poll(
      async () => {
        const scan = await currentScan(page, projectId)
        return scan.scan_number === scanNumber ? scan.status : 'OLDER_SCAN'
      },
      { timeout: SCAN_TIMEOUT, intervals: [1_000, 2_000] },
    )
    .toMatch(/^(COMPLETED|COMPLETED_WITH_WARNINGS|FAILED)$/)
  return currentScan(page, projectId)
}

export async function startScanViaApi(page: Page, projectId: number) {
  const scan = await ok<{ scan_number: number }>(
    await page.request.post(`/api/projects/${projectId}/scans`, {
      data: { scan_type: 'FULL', analysers: SCAN_ANALYSERS },
    }),
  )
  const finished = await waitForScanToFinish(page, projectId, scan.scan_number)
  expect(finished.status, 'setup scan must complete').toBe('COMPLETED')
  return finished
}

export async function findingsViaApi(
  page: Page,
  projectId: number,
  query: Record<string, string | number> = {},
): Promise<{ scan: { scan_number: number }; items: Finding[] }> {
  const params = new URLSearchParams(Object.entries(query).map(([k, v]) => [k, String(v)]))
  return ok(await page.request.get(`/api/projects/${projectId}/findings?${params}`))
}

/** One user, one uploaded v1 repository, one local project and one completed full scan. */
export async function projectWithCompletedScan(page: Page, label: string) {
  const user = await signUpViaApi(page, label)
  const repo = await uploadRepositoryViaApi(page, `${label}-repo`, 'sample-repo-v1.zip')
  const project = await createLocalProjectViaApi(page, `${label}-project`, repo.id)
  await startScanViaApi(page, project.id)
  return { user, repositoryId: repo.id, projectId: project.id }
}
