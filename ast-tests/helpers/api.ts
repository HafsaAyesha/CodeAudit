import { expect, type APIRequestContext } from '@playwright/test'
import { readFileSync } from 'node:fs'
import { verificationCode } from './email.ts'
import type { User } from './users.ts'

/** Small helpers that prepare test data through CodeAudit's real REST API. */

export async function registerAndVerify(request: APIRequestContext, user: User) {
  const register = await request.post('/api/auth/register', {
    data: { full_name: user.fullName, email: user.email, password: user.password, confirm_password: user.password },
  })
  expect(register.ok()).toBeTruthy()
  const code = await verificationCode(user.email)
  const verify = await request.post('/api/auth/verify-email', { data: { email: user.email, code } })
  expect(verify.ok()).toBeTruthy()
}

export async function loginViaApi(request: APIRequestContext, user: User) {
  const response = await request.post('/api/auth/login', { data: { email: user.email, password: user.password } })
  expect(response.ok()).toBeTruthy()
}

export async function uploadRepository(request: APIRequestContext, name: string, zipPath: string) {
  const response = await request.post('/api/local-repositories', {
    multipart: { name, file: { name: `${name}.zip`, mimeType: 'application/zip', buffer: readFileSync(zipPath) } },
  })
  expect(response.ok()).toBeTruthy()
  return (await response.json()) as { id: number }
}

export async function createProject(request: APIRequestContext, name: string, repositoryId: number) {
  const response = await request.post('/api/projects', {
    data: { name, source_type: 'LOCAL', local_repository_id: repositoryId },
  })
  expect(response.status()).toBe(201)
  return (await response.json()) as { id: number; name: string }
}

/** Starts a full scan with the Static Analysis Engine (the UI's default) and waits until it has finished. */
export async function runFullScan(request: APIRequestContext, projectId: number) {
  const start = await request.post(`/api/projects/${projectId}/scans`, {
    data: { scan_type: 'FULL', analysers: ['STATIC'] },
  })
  expect(start.ok()).toBeTruthy()
  await expect
    .poll(async () => (await (await request.get(`/api/projects/${projectId}/scans/current`)).json())?.status, {
      timeout: 150_000,
      intervals: [1_000],
    })
    .toBe('COMPLETED')
}
