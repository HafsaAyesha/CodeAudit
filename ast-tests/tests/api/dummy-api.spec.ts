import { expect, test } from '@playwright/test'

type Note = { id: number; title: string; body: string; done: boolean }

// API tests against the dummy notes API (dummy-api/server.mjs), not against CodeAudit.
// CodeAudit has no PATCH endpoint, so this small API covers all five methods:
// GET, POST, PUT, PATCH and DELETE. See api-codeaudit.spec.ts for CodeAudit's own API.
test.use({ baseURL: 'http://127.0.0.1:4599' })

test.describe('Dummy notes API', { tag: '@api' }, () => {
  test.beforeEach(async ({ request }) => {
    expect((await request.post('/api/reset')).status()).toBe(204)
  })

  async function createNote(request: import('@playwright/test').APIRequestContext, data: Partial<Note>) {
    const response = await request.post('/api/notes', { data })
    expect(response.status()).toBe(201)
    return (await response.json()) as Note
  }

  test('GET lists notes and filters them by done', async ({ request }) => {
    expect(await (await request.get('/api/notes')).json()).toEqual([])
    await createNote(request, { title: 'Open note' })
    await createNote(request, { title: 'Done note', done: true })

    const all = await request.get('/api/notes')
    expect(all.status()).toBe(200)
    expect(all.headers()['content-type']).toContain('application/json')
    expect(await all.json()).toHaveLength(2)

    const done = (await (await request.get('/api/notes', { params: { done: 'true' } })).json()) as Note[]
    expect(done.map((n) => n.title)).toEqual(['Done note'])
  })

  test('GET one note, and 404 for an unknown id', async ({ request }) => {
    const note = await createNote(request, { title: 'Read me', body: 'text' })
    const one = await request.get(`/api/notes/${note.id}`)
    expect(one.status()).toBe(200)
    expect(await one.json()).toEqual({ id: note.id, title: 'Read me', body: 'text', done: false })

    const missing = await request.get('/api/notes/999')
    expect(missing.status()).toBe(404)
    expect(await missing.json()).toEqual({ detail: 'Note not found' })
  })

  test('POST creates a note with defaults, and rejects a missing title', async ({ request }) => {
    const note = await createNote(request, { title: 'New note' })
    expect(note).toEqual({ id: 1, title: 'New note', body: '', done: false })

    const bad = await request.post('/api/notes', { data: { body: 'no title' } })
    expect(bad.status()).toBe(422)
    expect(await (await request.get('/api/notes')).json()).toHaveLength(1)
  })

  test('PUT replaces the whole note', async ({ request }) => {
    const note = await createNote(request, { title: 'Old', body: 'old body', done: true })
    const put = await request.put(`/api/notes/${note.id}`, { data: { title: 'Replaced' } })
    expect(put.status()).toBe(200)
    // Fields left out of a PUT go back to their defaults.
    expect(await put.json()).toEqual({ id: note.id, title: 'Replaced', body: '', done: false })
    expect(await (await request.get(`/api/notes/${note.id}`)).json()).toMatchObject({ title: 'Replaced', done: false })

    expect((await request.put(`/api/notes/${note.id}`, { data: { body: 'x' } })).status()).toBe(422)
    expect((await request.put('/api/notes/999', { data: { title: 'x' } })).status()).toBe(404)
  })

  test('PATCH changes only the fields sent', async ({ request }) => {
    const note = await createNote(request, { title: 'Keep me', body: 'keep this body' })
    const patch = await request.patch(`/api/notes/${note.id}`, { data: { done: true } })
    expect(patch.status()).toBe(200)
    // Unlike PUT, the title and body stay as they were.
    expect(await patch.json()).toEqual({ id: note.id, title: 'Keep me', body: 'keep this body', done: true })
    expect(await (await request.get(`/api/notes/${note.id}`)).json()).toMatchObject({ done: true, body: 'keep this body' })

    expect((await request.patch(`/api/notes/${note.id}`, { data: {} })).status()).toBe(422)
    expect((await request.patch(`/api/notes/${note.id}`, { data: { done: 'yes' } })).status()).toBe(422)
    expect((await request.patch(`/api/notes/${note.id}`, { data: { colour: 'red' } })).status()).toBe(422)
    expect((await request.patch('/api/notes/999', { data: { done: true } })).status()).toBe(404)
  })

  test('DELETE removes the note', async ({ request }) => {
    const note = await createNote(request, { title: 'Delete me' })
    const del = await request.delete(`/api/notes/${note.id}`)
    expect(del.status()).toBe(204)
    expect((await request.get(`/api/notes/${note.id}`)).status()).toBe(404)
    expect((await request.delete(`/api/notes/${note.id}`)).status()).toBe(404)
  })

  test('full lifecycle: POST, GET, PATCH, PUT, DELETE', async ({ request }) => {
    const created = await createNote(request, { title: 'Lifecycle' })
    await test.step('PATCH marks it done', async () => {
      expect(await (await request.patch(`/api/notes/${created.id}`, { data: { done: true } })).json()).toMatchObject({ done: true })
    })
    await test.step('PUT rewrites it', async () => {
      expect(await (await request.put(`/api/notes/${created.id}`, { data: { title: 'Rewritten', body: 'b' } })).json()).toEqual({
        id: created.id,
        title: 'Rewritten',
        body: 'b',
        done: false,
      })
    })
    await test.step('DELETE removes it and the list is empty', async () => {
      expect((await request.delete(`/api/notes/${created.id}`)).status()).toBe(204)
      expect(await (await request.get('/api/notes')).json()).toEqual([])
    })
  })
})
