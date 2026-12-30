// A stand-in for the CodeAudit backend, so the Playwright tests need only Node.js:
// no Docker, Python, PostgreSQL, Redis or Celery worker.
//
// It is TEST CODE: nothing in the app imports it and it is never deployed. It keeps everything in
// memory and answers only the API calls that the tests and the pages they open make. The answers
// have the same shape, status codes and messages as the real backend (they were recorded from it).
// Anything else gets a 501 naming the missing call, so a gap can never look like a pass.
//
// The same tests also run against the real backend: see README.md.
// Start it by hand with: node mock-backend/server.mjs
import { randomBytes, randomInt } from 'node:crypto'
import { readFileSync } from 'node:fs'
import { createServer } from 'node:http'
import { scanFiles } from './scanner.mjs'
import { readZip } from './zip.mjs'

const PORT = Number(process.env.MOCK_BACKEND_PORT ?? 4600)
const COOKIE = 'codeaudit_session'
const loadJson = (name) => JSON.parse(readFileSync(new URL(`./data/${name}`, import.meta.url), 'utf8'))
const FIXED = loadJson('fixed-answers.json')
const RULES = loadJson('rules.json')

// How long a scan stays QUEUED, then RUNNING, so tests still have something to wait for.
const QUEUED_MS = 500
const RUNNING_MS = 1_500

// ---------------------------------------------------------------- data (in memory)
const users = new Map() // email -> user
const sessions = new Map() // cookie token -> user
const codes = new Map() // email -> the 6-digit code that the real backend would send by email
let repositories = []
let projects = []
let nextId = 1

// ---------------------------------------------------------------- answers
class ApiError extends Error {
  constructor(status, code, message, extra = {}) {
    super(message)
    this.status = status
    this.detail = { code, message, ...extra }
  }
}
const fieldError = (status, code, field, message) => new ApiError(status, code, message, { fields: { [field]: message } })
const invalid = (fields) => new ApiError(422, 'validation_error', 'Please correct the highlighted fields.', { fields })
const notFound = (what) => new ApiError(404, 'not_found', `${what} not found.`)

const now = () => new Date().toISOString()
const noFindings = () => ({ CRITICAL: 0, HIGH: 0, MEDIUM: 0, LOW: 0 })

function countBySeverity(findings) {
  const counts = noFindings()
  for (const f of findings) counts[f.severity]++
  return counts
}

const userOut = (u) => ({ id: u.id, full_name: u.fullName, email: u.email, theme: 'LIGHT', default_findings_filters: null })

function repositoryOut(repo) {
  const project = projects.find((p) => p.repositoryId === repo.id)
  const version = {
    version_number: 1,
    archive_size_bytes: repo.archiveSize,
    extracted_size_bytes: repo.files.reduce((sum, f) => sum + f.size, 0),
    python_file_count: repo.files.filter((f) => f.path.endsWith('.py')).length,
    uploaded_at: repo.createdAt,
    scan_numbers: project ? project.scans.map((s) => s.number) : [],
  }
  return {
    id: repo.id,
    name: repo.name,
    latest_version: 1,
    created_at: repo.createdAt,
    linked_project: project?.name ?? null,
    current: version,
    versions: [version],
  }
}

/** The scan's status follows the clock: QUEUED, then RUNNING, then COMPLETED. */
function scanStatus(scan) {
  const age = Date.now() - scan.queuedAt
  if (age < QUEUED_MS) return 'QUEUED'
  return age < QUEUED_MS + RUNNING_MS ? 'RUNNING' : 'COMPLETED'
}

function scanOut(scan) {
  const status = scanStatus(scan)
  const done = status === 'COMPLETED'
  const started = status !== 'QUEUED'
  const bySeverity = countBySeverity(scan.findings)
  const total = scan.findings.length
  return {
    id: scan.id,
    diff: null,
    scan_number: scan.number,
    scan_type: 'FULL',
    diff_mode: null,
    pr_number: null,
    base_revision: null,
    head_revision: started ? 'v1' : null,
    source_context: `local:${scan.repositoryId}`,
    selected_analysers: ['STATIC'],
    status,
    current_stage: status === 'RUNNING' ? 'ANALYSING' : null,
    failure_reason: null,
    warnings: [],
    changed_file_count: null,
    summary: done
      ? {
          new: total,
          open: total,
          fixed: 0,
          reopened: 0,
          reported: total,
          by_analyser: { STATIC: total },
          by_severity: bySeverity,
          parsed_files: scan.fileCount,
          unparsable_files: 0,
        }
      : null,
    queued_at: new Date(scan.queuedAt).toISOString(),
    started_at: started ? new Date(scan.queuedAt + QUEUED_MS).toISOString() : null,
    finished_at: done ? new Date(scan.queuedAt + QUEUED_MS + RUNNING_MS).toISOString() : null,
    analyser_runs: [
      {
        analyser: 'STATIC',
        status: { QUEUED: 'NOT_RUN', RUNNING: 'RUNNING', COMPLETED: 'DONE' }[status],
        duration_ms: done ? RUNNING_MS : null,
        error_message: null,
      },
    ],
  }
}

const lastScan = (project) => project.scans.at(-1)
const activeScan = (project) => project.scans.find((s) => scanStatus(s) !== 'COMPLETED')
const completedScan = (project) => project.scans.findLast((s) => scanStatus(s) === 'COMPLETED')

function projectOut(project) {
  const repo = repositories.find((r) => r.id === project.repositoryId)
  const last = lastScan(project) && scanOut(lastScan(project))
  return {
    id: project.id,
    name: project.name,
    source_type: 'LOCAL',
    github_repo_full_name: null,
    branch: null,
    local_repository_id: repo.id,
    local_repository_name: repo.name,
    local_version: 1,
    local_uploaded_at: repo.createdAt,
    created_at: project.createdAt,
    updated_at: project.updatedAt,
    last_scan: last
      ? { scan_number: last.scan_number, status: last.status, finished_at: last.finished_at, queued_at: last.queued_at }
      : null,
    open_findings: countBySeverity(completedScan(project)?.findings ?? []),
    has_active_work: Boolean(activeScan(project)),
  }
}

function dashboardOut(project) {
  const done = completedScan(project)
  const active = activeScan(project)
  const findings = done?.findings ?? []
  return {
    latest_scan: lastScan(project) ? scanOut(lastScan(project)) : null,
    latest_completed_scan_number: done?.number ?? null,
    open_by_severity: countBySeverity(findings),
    open_by_analyser: { STATIC: findings.length, ML: 0, ARCHITECTURE: 0, SE_STANDARDS: 0 },
    changes: done ? { scan_number: done.number, compared_with: null, new: findings.length, fixed: 0 } : null,
    recent_scans: project.scans.map(scanOut).reverse(),
    active_scan: active ? scanOut(active) : null,
  }
}

function findingsOut(project, query) {
  const scan = completedScan(project)
  if (!scan) throw new ApiError(404, 'no_completed_scan', 'No completed scan yet.')
  const supported = ['status', 'severity', 'sort', 'order', 'scan']
  const unknown = [...query.keys()].find((k) => !supported.includes(k))
  if (unknown || (query.get('sort') ?? 'severity') !== 'severity' || (query.get('order') ?? 'asc') !== 'asc')
    throw new ApiError(501, 'not_in_mock', `The mock backend cannot filter findings by: ${query}`)
  const status = query.getAll('status')
  const severity = query.getAll('severity')
  const items = scan.findings.filter(
    (f) => (!status.length || status.includes(f.status)) && (!severity.length || severity.includes(f.severity)),
  )
  const unique = (key) => [...new Set(scan.findings.map((f) => f[key]))].sort()
  const out = scanOut(scan)
  return {
    scan: out,
    is_latest: true,
    scans: [{ scan_number: scan.number, scan_type: 'FULL', head_revision: 'v1', finished_at: out.finished_at }],
    total: scan.findings.length,
    count: items.length,
    facets: { categories: unique('category'), files: unique('file_path'), analysers: scan.findings.length ? ['STATIC'] : [] },
    architecture_ran: false,
    // The list leaves out the details, like the real API.
    items: items.map(({ rule_description, default_severity, evidence, last_scan_number, ...listed }) => listed),
  }
}

// ---------------------------------------------------------------- checks
const EMAIL = /^[^\s@]+@[^\s@]+\.[^\s@]+$/
const PASSWORD_RULE = 'At least 8 characters, with letters and numbers'
const strongPassword = (p) => typeof p === 'string' && p.length >= 8 && /[A-Za-z]/.test(p) && /\d/.test(p)

/** The user's own project; somebody else's looks the same as a missing one (404). */
function ownProject(user, id) {
  const project = projects.find((p) => p.id === Number(id) && p.userId === user.id)
  if (!project) throw notFound('Project')
  return project
}

function ownRepository(user, id, what = 'Repository') {
  const repo = repositories.find((r) => r.id === Number(id) && r.userId === user.id)
  if (!repo) throw notFound(what)
  return repo
}

function checkProjectName(user, name, except) {
  if (typeof name !== 'string' || !name.trim()) throw invalid({ name: 'Project name is required.' })
  if (projects.some((p) => p.userId === user.id && p !== except && p.name.toLowerCase() === name.trim().toLowerCase()))
    throw fieldError(409, 'name_taken', 'name', 'You already have a project with this name.')
}

// ---------------------------------------------------------------- the API calls
// [method, path, needs login, handler]. ":id" parts of the path arrive in `ids`.
const routes = [
  ['GET', '/api/health/ready', false, () => [200, { status: 'ok', database: 'ok' }]],

  // Sign-up, email code, log in, log out
  ['POST', '/api/auth/register', false, ({ body }) => {
    const fields = {}
    if (!body.full_name?.trim()) fields.full_name = 'Full name is required'
    if (!EMAIL.test(body.email ?? '')) fields.email = 'Please enter a valid email address.'
    if (!strongPassword(body.password)) fields.password = PASSWORD_RULE
    if (Object.keys(fields).length) throw invalid(fields)
    if (body.password !== body.confirm_password) throw invalid({ confirm_password: 'Passwords do not match.' })
    const email = body.email.toLowerCase()
    if (users.get(email)) throw fieldError(409, 'email_taken', 'email', 'Email already registered. Please log in.')
    const user = { id: nextId++, fullName: body.full_name.trim(), email, password: body.password, verified: false }
    users.set(email, user)
    codes.set(email, String(randomInt(0, 1_000_000)).padStart(6, '0'))
    return [201, userOut(user)]
  }],
  ['POST', '/api/auth/verify-email', false, ({ body }) => {
    const user = users.get(body.email?.toLowerCase())
    if (!user || codes.get(user.email) !== body.code) throw fieldError(422, 'code_wrong', 'code', 'That code is not correct.')
    user.verified = true
    codes.delete(user.email)
    return [200, { message: 'Email verified. Please log in.' }]
  }],
  ['POST', '/api/auth/login', false, ({ body, setCookie }) => {
    const user = users.get(body.email?.toLowerCase())
    if (!user || user.password !== body.password) throw new ApiError(401, 'invalid_credentials', 'Invalid email or password.')
    if (!user.verified)
      throw new ApiError(401, 'email_not_verified', 'Please verify your email first. Enter the code we sent you.')
    const token = randomBytes(32).toString('base64url')
    sessions.set(token, user)
    setCookie(`${COOKIE}=${token}; HttpOnly; Path=/; SameSite=lax`)
    return [200, userOut(user)]
  }],
  ['POST', '/api/auth/logout', true, ({ token, setCookie }) => {
    sessions.delete(token)
    setCookie(`${COOKIE}=""; Max-Age=0; Path=/; SameSite=lax`)
    return [204]
  }],

  // Profile
  ['GET', '/api/me', true, ({ user }) => [200, userOut(user)]],
  ['PUT', '/api/me', true, ({ user, body }) => {
    if (!body.full_name?.trim()) throw invalid({ full_name: 'Full name is required' })
    if (body.email?.toLowerCase() !== user.email) throw new ApiError(501, 'not_in_mock', 'The mock backend cannot change the email.')
    user.fullName = body.full_name.trim()
    return [200, userOut(user)]
  }],
  ['POST', '/api/me/password', true, ({ user, body }) => {
    if (body.current_password !== user.password)
      throw fieldError(400, 'wrong_password', 'current_password', 'Current password is incorrect.')
    throw new ApiError(501, 'not_in_mock', 'The mock backend cannot change the password.')
  }],
  ['GET', '/api/me/running-jobs', true, ({ user }) => [
    200,
    { running: projects.some((p) => p.userId === user.id && activeScan(p)) },
  ]],
  ['POST', '/api/me/delete', true, ({ user, body, setCookie }) => {
    if (body.password !== user.password) throw fieldError(400, 'wrong_password', 'password', 'Password is incorrect.')
    projects = projects.filter((p) => p.userId !== user.id)
    repositories = repositories.filter((r) => r.userId !== user.id)
    for (const [token, owner] of sessions) if (owner === user) sessions.delete(token)
    users.delete(user.email)
    setCookie(`${COOKIE}=""; Max-Age=0; Path=/; SameSite=lax`)
    return [204]
  }],
  ['GET', '/api/me/llm-providers', true, () => [200, FIXED.llmProviders]],
  ['GET', '/api/github/connection', true, () => [200, FIXED.githubConnection]],

  // Local repositories (ZIP uploads)
  ['GET', '/api/local-repositories', true, ({ user }) => [
    200,
    repositories.filter((r) => r.userId === user.id).map(repositoryOut).reverse(),
  ]],
  ['POST', '/api/local-repositories', true, async ({ user, form }) => {
    const data = await form()
    const name = String(data.get('name') ?? '').trim()
    const file = data.get('file')
    if (!/^[\w .-]{1,100}$/.test(name)) throw invalid({ name: 'Use 1 to 100 letters, numbers, spaces, dots, dashes or underscores.' })
    if (!(file instanceof File) || !file.name.toLowerCase().endsWith('.zip')) throw invalid({ file: 'Choose a .zip file.' })
    if (repositories.some((r) => r.userId === user.id && r.name.toLowerCase() === name.toLowerCase()))
      throw fieldError(409, 'name_taken', 'name', 'You already have a repository with this name.')
    const bytes = Buffer.from(await file.arrayBuffer())
    const files = readZip(bytes)
    if (!files) throw new ApiError(422, 'archive_rejected', 'This file is not a valid ZIP archive.')
    if (!files.some((f) => f.path.endsWith('.py')))
      throw new ApiError(422, 'archive_rejected', 'This archive contains no Python files.')
    const repo = { id: nextId++, userId: user.id, name, files, archiveSize: bytes.length, createdAt: now() }
    repositories.push(repo)
    return [201, repositoryOut(repo)]
  }],
  ['DELETE', '/api/local-repositories/:id', true, ({ user, ids }) => {
    const repo = ownRepository(user, ids[0])
    if (projects.some((p) => p.repositoryId === repo.id))
      throw new ApiError(409, 'linked_to_project', 'Delete the linked project first.')
    repositories = repositories.filter((r) => r !== repo)
    return [204]
  }],

  // Projects
  ['GET', '/api/projects', true, ({ user }) => [200, projects.filter((p) => p.userId === user.id).map(projectOut).reverse()]],
  ['POST', '/api/projects', true, ({ user, body }) => {
    if (body.source_type !== 'LOCAL') throw new ApiError(501, 'not_in_mock', 'The mock backend has no GitHub projects.')
    checkProjectName(user, body.name)
    const repo = ownRepository(user, body.local_repository_id, 'Local repository')
    if (projects.some((p) => p.repositoryId === repo.id))
      throw new ApiError(409, 'repository_linked', 'This local repository is already linked to a project.', {
        fields: { local_repository_id: 'Already linked to another project.' },
      })
    const created = now()
    const project = {
      id: nextId++,
      userId: user.id,
      name: body.name.trim(),
      repositoryId: repo.id,
      scans: [],
      createdAt: created,
      updatedAt: created,
    }
    projects.push(project)
    return [201, projectOut(project)]
  }],
  ['GET', '/api/projects/:id', true, ({ user, ids }) => [200, projectOut(ownProject(user, ids[0]))]],
  ['PUT', '/api/projects/:id', true, ({ user, ids, body }) => {
    const project = ownProject(user, ids[0])
    checkProjectName(user, body.name, project)
    project.name = body.name.trim()
    project.updatedAt = now()
    return [200, projectOut(project)]
  }],
  ['DELETE', '/api/projects/:id', true, ({ user, ids }) => {
    const project = ownProject(user, ids[0])
    if (activeScan(project))
      throw new ApiError(409, 'work_running', 'Wait for the running scan, fix generation or validation to finish.')
    projects = projects.filter((p) => p !== project)
    return [204]
  }],
  ['GET', '/api/projects/:id/settings', true, ({ user, ids }) => [
    200,
    { ...FIXED.projectSettings, updated_at: ownProject(user, ids[0]).createdAt },
  ]],
  ['GET', '/api/analysis/rules', true, () => [200, RULES]],
  ['GET', '/api/projects/:id/dashboard', true, ({ user, ids }) => [200, dashboardOut(ownProject(user, ids[0]))]],

  // Scans and findings
  ['GET', '/api/projects/:id/scan-options', true, ({ user, ids }) => [
    200,
    { ...FIXED.scanOptions, active_scan: Boolean(activeScan(ownProject(user, ids[0]))) },
  ]],
  ['GET', '/api/projects/:id/scans', true, ({ user, ids }) => [200, ownProject(user, ids[0]).scans.map(scanOut).reverse()]],
  ['POST', '/api/projects/:id/scans', true, ({ user, ids, body }) => {
    const project = ownProject(user, ids[0])
    if (activeScan(project)) throw new ApiError(409, 'scan_running', 'A scan is already running for this project.')
    if (project.scans.length) throw new ApiError(501, 'not_in_mock', 'The mock backend runs one scan per project.')
    if (body.scan_type !== 'FULL' || String(body.analysers) !== 'STATIC')
      throw new ApiError(501, 'not_in_mock', 'The mock backend runs only full scans with Static Analysis.')
    const { id: repositoryId, files } = repositories.find((r) => r.id === project.repositoryId)
    const scan = {
      id: nextId++,
      number: 1,
      repositoryId,
      queuedAt: Date.now(),
      findings: scanFiles(files, 1),
      fileCount: files.filter((f) => f.path.endsWith('.py')).length,
    }
    project.scans.push(scan)
    return [201, scanOut(scan)]
  }],
  ['GET', '/api/projects/:id/scans/current', true, ({ user, ids }) => {
    const scan = lastScan(ownProject(user, ids[0]))
    return [200, scan ? scanOut(scan) : null]
  }],
  // The page asks for this in case the server has no scan worker. The real backend answers 409
  // when a worker runs the scans, and so does the mock.
  ['POST', '/api/projects/:id/scans/:number/run', true, ({ user, ids }) => {
    ownProject(user, ids[0])
    throw new ApiError(409, 'worker_runs_scans', 'Scans are run by the worker on this server.')
  }],
  ['GET', '/api/projects/:id/findings', true, ({ user, ids, query }) => [200, findingsOut(ownProject(user, ids[0]), query)]],
  ['GET', '/api/projects/:id/findings/:finding', true, ({ user, ids }) => {
    const finding = completedScan(ownProject(user, ids[0]))?.findings.find((f) => f.id === ids[1])
    if (!finding) throw notFound('Finding')
    return [200, finding]
  }],
].map(([method, path, login, handler]) => ({
  method,
  pattern: new RegExp(`^${path.replace(/:\w+/g, '([\\w-]+)')}$`),
  login,
  handler,
}))

// ---------------------------------------------------------------- HTTP server
async function handle(req) {
  const url = new URL(req.url, 'http://localhost')
  const chunks = []
  for await (const chunk of req) chunks.push(chunk)
  const raw = Buffer.concat(chunks)

  if (url.pathname === '/health') return { status: 200, body: { status: 'ok' } }
  // Instead of an inbox: helpers/email.ts reads the sign-up code here.
  if (url.pathname === '/test/verification-code')
    return { status: 200, body: { code: codes.get(url.searchParams.get('email')?.toLowerCase()) ?? null } }

  const route = routes.find((r) => r.method === req.method && r.pattern.test(url.pathname))
  if (!route)
    throw new ApiError(501, 'not_in_mock', `The mock backend does not know ${req.method} ${url.pathname}. Add it to mock-backend/server.mjs.`)

  const token = new RegExp(`(?:^|;\\s*)${COOKIE}=([^;]+)`).exec(req.headers.cookie ?? '')?.[1]
  const user = sessions.get(token)
  if (route.login && !user) throw new ApiError(401, 'not_authenticated', 'Please log in.')

  let body = {}
  if (raw.length && req.headers['content-type']?.startsWith('application/json')) {
    try {
      body = JSON.parse(raw.toString('utf8')) ?? {}
    } catch {
      throw new ApiError(422, 'validation_error', 'The request body is not valid JSON.')
    }
  }
  let cookie
  const [status, answer] = await route.handler({
    user,
    token,
    body,
    query: url.searchParams,
    ids: route.pattern.exec(url.pathname).slice(1),
    form: () => new Response(raw, { headers: { 'content-type': req.headers['content-type'] ?? '' } }).formData(),
    setCookie: (value) => (cookie = value),
  })
  return { status, body: answer, cookie }
}

createServer(async (req, res) => {
  let result
  try {
    result = await handle(req)
  } catch (error) {
    if (!(error instanceof ApiError)) console.error(error)
    else if (error.status === 501) console.error(error.message)
    result =
      error instanceof ApiError
        ? { status: error.status, body: { detail: error.detail } }
        : { status: 500, body: { detail: { code: 'mock_error', message: String(error) } } }
  }
  const headers = {}
  if (result.cookie) headers['Set-Cookie'] = result.cookie
  if (result.status === 204) return res.writeHead(204, headers).end()
  res.writeHead(result.status, { ...headers, 'Content-Type': 'application/json' }).end(JSON.stringify(result.body))
}).listen(PORT, '127.0.0.1', () => console.log(`Mock CodeAudit backend on http://127.0.0.1:${PORT}`))
