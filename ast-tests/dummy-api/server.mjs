// A dummy REST API used only by the Playwright API tests in this folder.
// It is NOT part of CodeAudit: nothing in the app imports it and it is never deployed.
// It exists so the lab's API testing requirement can exercise all five methods,
// including PATCH, which the CodeAudit backend does not offer.
//
// Resource: /api/notes, kept in memory. Start it with: node tests/dummy-api/server.mjs
import { createServer } from 'node:http'

const PORT = Number(process.env.DUMMY_API_PORT ?? 4599)

let notes = new Map()
let nextId = 1

function reset() {
  notes = new Map()
  nextId = 1
}

function send(res, status, body) {
  res.writeHead(status, { 'Content-Type': 'application/json' })
  res.end(body === undefined ? '' : JSON.stringify(body))
}

async function readJson(req) {
  let raw = ''
  for await (const chunk of req) raw += chunk
  if (!raw) return {}
  try {
    return JSON.parse(raw)
  } catch {
    return null
  }
}

/** A full note needs a non-empty string title; body defaults to "" and done to false. */
function validFull(data) {
  return data && typeof data.title === 'string' && data.title.trim() !== ''
}

/** A partial update may hold only known fields, each of the right type. */
function validPartial(data) {
  if (!data || typeof data !== 'object' || Object.keys(data).length === 0) return false
  const types = { title: 'string', body: 'string', done: 'boolean' }
  return Object.entries(data).every(([k, v]) => types[k] && typeof v === types[k] && (k !== 'title' || v.trim() !== ''))
}

const server = createServer(async (req, res) => {
  const url = new URL(req.url, `http://${req.headers.host}`)
  const parts = url.pathname.split('/').filter(Boolean) // ['api', 'notes', ':id']

  if (url.pathname === '/health') return send(res, 200, { status: 'ok' })
  if (req.method === 'POST' && url.pathname === '/api/reset') {
    reset()
    return send(res, 204)
  }
  if (parts[0] !== 'api' || parts[1] !== 'notes' || parts.length > 3) return send(res, 404, { detail: 'Not found' })

  // Collection: /api/notes
  if (parts.length === 2) {
    if (req.method === 'GET') {
      let items = [...notes.values()]
      const done = url.searchParams.get('done')
      if (done !== null) items = items.filter((n) => String(n.done) === done)
      return send(res, 200, items)
    }
    if (req.method === 'POST') {
      const data = await readJson(req)
      if (!validFull(data)) return send(res, 422, { detail: 'title is required' })
      const note = { id: nextId++, title: data.title, body: data.body ?? '', done: data.done ?? false }
      notes.set(note.id, note)
      return send(res, 201, note)
    }
    return send(res, 405, { detail: 'Method not allowed' })
  }

  // Item: /api/notes/:id
  const id = Number(parts[2])
  const note = notes.get(id)
  if (!note) return send(res, 404, { detail: 'Note not found' })

  switch (req.method) {
    case 'GET':
      return send(res, 200, note)
    case 'PUT': {
      // Replaces the whole note: missing fields go back to their defaults.
      const data = await readJson(req)
      if (!validFull(data)) return send(res, 422, { detail: 'title is required' })
      const replaced = { id, title: data.title, body: data.body ?? '', done: data.done ?? false }
      notes.set(id, replaced)
      return send(res, 200, replaced)
    }
    case 'PATCH': {
      // Changes only the fields sent.
      const data = await readJson(req)
      if (!validPartial(data)) return send(res, 422, { detail: 'send at least one of title, body, done' })
      const patched = { ...note, ...data, id }
      notes.set(id, patched)
      return send(res, 200, patched)
    }
    case 'DELETE':
      notes.delete(id)
      return send(res, 204)
    default:
      return send(res, 405, { detail: 'Method not allowed' })
  }
})

server.listen(PORT, '127.0.0.1', () => console.log(`Dummy API on http://127.0.0.1:${PORT}`))
