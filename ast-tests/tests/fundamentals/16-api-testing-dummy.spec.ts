import { expect, test } from '@playwright/test'

// API tests against the dummy notes API (dummy-api/server.mjs), not against CodeAudit.
// CodeAudit has no PATCH endpoint, so this small API covers all five methods:
// GET, POST, PUT, PATCH and DELETE. See 16-api-testing-codeaudit.spec.ts for CodeAudit's own API.
test.use({ baseURL: 'http://127.0.0.1:4599' })

test.describe('Dummy notes API', { tag: '@api' }, () => {
  // Every test starts with exactly one note, which gets id 1.
  test.beforeEach(async ({ request }) => {
    await request.post('/api/reset')
    const response = await request.post('/api/notes', { data: { title: 'First', body: 'text' } })
    expect(response.status()).toBe(201)
  })

  test('GET lists all notes', async ({ request }) => {
    const response = await request.get('/api/notes')
    expect(response.status()).toBe(200)
    expect(await response.json()).toEqual([{ id: 1, title: 'First', body: 'text', done: false }])
  })

  test('GET returns one note, and 404 for an unknown id', async ({ request }) => {
    const found = await request.get('/api/notes/1')
    expect(found.status()).toBe(200)
    expect(await found.json()).toEqual({ id: 1, title: 'First', body: 'text', done: false })

    const missing = await request.get('/api/notes/999')
    expect(missing.status()).toBe(404)
  })

  test('POST creates a note, and rejects a missing title with 422', async ({ request }) => {
    const created = await request.post('/api/notes', { data: { title: 'Second' } })
    expect(created.status()).toBe(201)
    expect(await created.json()).toEqual({ id: 2, title: 'Second', body: '', done: false })

    const rejected = await request.post('/api/notes', { data: { body: 'no title' } })
    expect(rejected.status()).toBe(422)
  })

  test('PUT replaces the whole note', async ({ request }) => {
    const response = await request.put('/api/notes/1', { data: { title: 'Replaced' } })
    expect(response.status()).toBe(200)
    // The body was not sent, so PUT empties it.
    expect(await response.json()).toEqual({ id: 1, title: 'Replaced', body: '', done: false })
  })

  test('PATCH changes only the fields sent', async ({ request }) => {
    const response = await request.patch('/api/notes/1', { data: { done: true } })
    expect(response.status()).toBe(200)
    // Unlike PUT, the title and body stay as they were.
    expect(await response.json()).toEqual({ id: 1, title: 'First', body: 'text', done: true })
  })

  test('DELETE removes the note', async ({ request }) => {
    const deleted = await request.delete('/api/notes/1')
    expect(deleted.status()).toBe(204)

    const missing = await request.get('/api/notes/1')
    expect(missing.status()).toBe(404)
  })
})
