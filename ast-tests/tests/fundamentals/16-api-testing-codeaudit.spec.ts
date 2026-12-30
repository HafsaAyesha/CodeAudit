import { request as playwrightRequest, type APIRequestContext } from '@playwright/test'
import { expect, test, testData } from '../../fixtures/test-fixtures.ts'
import { registerAndVerify, uploadRepository } from '../../helpers/api.ts'
import { newUser } from '../../helpers/users.ts'

// API testing against CodeAudit's real REST API: GET, POST, PUT and DELETE.
// (CodeAudit has no PATCH endpoint; PATCH is tested in 16-api-testing-dummy.spec.ts.)
test.describe('CodeAudit REST API', { tag: '@api' }, () => {
  test.describe.configure({ mode: 'serial' }) // the tests below share one user and run in order

  const user = newUser('api')
  let api: APIRequestContext // keeps the session cookie between requests
  let repositoryId = 0
  let projectId = 0

  test.beforeAll(async () => {
    api = await playwrightRequest.newContext({ baseURL: 'http://127.0.0.1:4174' })
  })

  test.afterAll(async () => {
    await api.dispose()
  })

  test('GET /api/health/ready says the backend and database are up', async () => {
    const response = await api.get('/api/health/ready')
    expect(response.status()).toBe(200)
    expect(await response.json()).toEqual({ status: 'ok', database: 'ok' })
  })

  test('GET /api/me without a session is 401', async () => {
    const response = await api.get('/api/me')
    expect(response.status()).toBe(401)
  })

  test('POST /api/auth/register rejects a weak password with 422', async () => {
    const response = await api.post('/api/auth/register', {
      data: { full_name: 'Weak', email: newUser('weak').email, password: 'short', confirm_password: 'short' },
    })
    expect(response.status()).toBe(422)
  })

  test('POST register + verify + login, then GET /api/me', async () => {
    await registerAndVerify(api, user)
    const login = await api.post('/api/auth/login', { data: { email: user.email, password: user.password } })
    expect(login.status()).toBe(200)
    const me = await api.get('/api/me')
    expect(me.status()).toBe(200)
    expect(await me.json()).toMatchObject({ email: user.email, full_name: user.fullName })
  })

  test('PUT /api/me updates the profile', async () => {
    const response = await api.put('/api/me', { data: { full_name: 'AST API Renamed', email: user.email } })
    expect(response.status()).toBe(200)
    expect((await response.json()).full_name).toBe('AST API Renamed')
  })

  test('POST /api/local-repositories uploads a ZIP (multipart)', async () => {
    const repo = await uploadRepository(api, `api-repo-${Date.now()}`, testData('repositories/sample-repo-v1.zip'))
    repositoryId = repo.id
    expect(repositoryId).toBeGreaterThan(0)
  })

  test('POST /api/projects creates a project (201)', async () => {
    const response = await api.post('/api/projects', {
      data: { name: 'API project', source_type: 'LOCAL', local_repository_id: repositoryId },
    })
    expect(response.status()).toBe(201)
    const project = await response.json()
    projectId = project.id
    expect(project).toMatchObject({ name: 'API project', source_type: 'LOCAL', local_repository_id: repositoryId })
  })

  test('POST /api/projects with a duplicate name is refused', async () => {
    const response = await api.post('/api/projects', {
      data: { name: 'API project', source_type: 'LOCAL', local_repository_id: repositoryId },
    })
    expect(response.ok()).toBe(false)
  })

  test('GET /api/projects lists it and GET /api/projects/:id returns it', async () => {
    const list = await api.get('/api/projects')
    expect(list.status()).toBe(200)
    expect((await list.json()).map((p: { id: number }) => p.id)).toContain(projectId)
    const one = await api.get(`/api/projects/${projectId}`)
    expect((await one.json()).name).toBe('API project')
  })

  test('PUT /api/projects/:id renames the project', async () => {
    const response = await api.put(`/api/projects/${projectId}`, { data: { name: 'API project renamed' } })
    expect(response.status()).toBe(200)
    expect((await response.json()).name).toBe('API project renamed')
  })

  test('DELETE /api/projects/:id removes it (204), then GET is 404', async () => {
    expect((await api.delete(`/api/projects/${projectId}`)).status()).toBe(204)
    expect((await api.get(`/api/projects/${projectId}`)).status()).toBe(404)
  })

  test('DELETE /api/local-repositories/:id removes the repository', async () => {
    expect((await api.delete(`/api/local-repositories/${repositoryId}`)).status()).toBe(204)
    const repos = await (await api.get('/api/local-repositories')).json()
    expect(repos).toEqual([])
  })
})
