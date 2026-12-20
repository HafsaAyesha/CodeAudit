// Module 8 results in the UI: the findings list (default order, filters, sorting, empty result)
// and finding details (MK8.1, MK8.2). The page itself belongs to Module 13 in the module
// mapping; these tests check how static-analysis findings are presented.
// Split from src/presentation/pages/project/findings/findings.test.tsx; test names are unchanged.
import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes, useLocation } from 'react-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { User } from '../../../src/business/entities/auth'
import type { ProvidersOverview } from '../../../src/business/entities/ai'
import { fixesApi, providersApi } from '../../../src/persistence/api/endpoints/ai'
import type { Finding, FindingsPage as Page } from '../../../src/business/entities/findings'
import { findingsApi } from '../../../src/persistence/api/endpoints/findings'
import type { Project } from '../../../src/business/entities/projects'
import { projectsApi } from '../../../src/persistence/api/endpoints/projects'
import type { Scan } from '../../../src/business/entities/scans'
import { AuthContext } from '../../../src/business/state/auth'
import ProjectLayout from '../../../src/presentation/layouts/ProjectLayout'
import DashboardPage from '../../../src/presentation/pages/project/DashboardPage'
import FindingsPage from '../../../src/presentation/pages/project/findings/FindingsPage'

vi.mock('../../../src/persistence/api/endpoints/projects', () => ({ projectsApi: { get: vi.fn() } }))
vi.mock('../../../src/persistence/api/endpoints/ai', async (orig) => ({
  ...(await orig<typeof import('../../../src/persistence/api/endpoints/ai')>()),
  providersApi: { list: vi.fn(), save: vi.fn(), remove: vi.fn(), setDefault: vi.fn() },
  fixesApi: { list: vi.fn(), request: vi.fn(), regenerate: vi.fn(), reject: vi.fn() },
}))
vi.mock('../../../src/persistence/api/endpoints/scans', async (orig) => ({
  ...(await orig<typeof import('../../../src/persistence/api/endpoints/scans')>()),
  scansApi: { options: vi.fn(), start: vi.fn(), current: vi.fn(), history: vi.fn() },
}))
vi.mock('../../../src/persistence/api/endpoints/findings', async (orig) => ({
  ...(await orig<typeof import('../../../src/persistence/api/endpoints/findings')>()),
  findingsApi: { dashboard: vi.fn(), list: vi.fn(), detail: vi.fn(), setStatus: vi.fn(), export: vi.fn() },
  downloadBlob: vi.fn(),
}))

const project: Project = {
  id: 7, name: 'inventory-api', source_type: 'LOCAL', github_repo_full_name: null, branch: null,
  local_repository_id: 3, local_repository_name: 'legacy-billing', local_version: 2,
  local_uploaded_at: '2026-10-18T10:00:00Z', created_at: '', updated_at: '', last_scan: null,
  open_findings: { CRITICAL: 1, HIGH: 0, MEDIUM: 0, LOW: 0 }, has_active_work: false,
}

const scan: Scan = {
  id: 2, diff: null, scan_number: 2, scan_type: 'FULL', diff_mode: null, pr_number: null, base_revision: null,
  head_revision: 'v2', source_context: 'local:3', selected_analysers: ['STATIC', 'SE_STANDARDS'],
  status: 'COMPLETED', current_stage: null, failure_reason: null, warnings: [], changed_file_count: null,
  summary: {
    reported: 2, open: 2, by_severity: { CRITICAL: 1, HIGH: 0, MEDIUM: 0, LOW: 1 }, by_analyser: { STATIC: 1, SE_STANDARDS: 1 },
    new: 1, reopened: 0, fixed: 3, parsed_files: 4, unparsable_files: 0,
  },
  queued_at: '2026-10-20T10:00:00Z', started_at: '2026-10-20T10:00:01Z', finished_at: '2026-10-20T10:01:00Z',
  analyser_runs: [],
}

const f1: Finding = {
  id: 'a', rule_id: 'CA-SEC-001', rule_name: 'Unsafe code execution', category: 'Security', severity: 'CRITICAL',
  file_path: 'app/a.py', line_start: 2, line_end: 2, message: 'eval() runs code built from a non-constant value.',
  analysers: ['STATIC'], status: 'OPEN', confidence: null, first_scan_number: 1, fixed_in_scan_number: null,
}
const f2: Finding = {
  ...f1, id: 'b', rule_id: 'CA-SE-005', rule_name: 'High cyclomatic complexity', category: 'Maintainability',
  severity: 'LOW', file_path: 'app/b.py', line_start: 10, line_end: 10, analysers: ['SE_STANDARDS'], status: 'IGNORED',
  message: 'run() has cyclomatic complexity 14 (limit 10).',
}

function makePage(items: Finding[]): Page {
  return {
    scan, is_latest: true,
    scans: [{ scan_number: 2, scan_type: 'FULL', head_revision: 'v2', finished_at: scan.finished_at }, { scan_number: 1, scan_type: 'FULL', head_revision: 'v1', finished_at: null }],
    total: 5, count: items.length,
    facets: { categories: ['Maintainability', 'Security'], files: ['app/a.py', 'app/b.py'], analysers: ['STATIC', 'SE_STANDARDS'] },
    architecture_ran: false, items,
  }
}

function Where() {
  const loc = useLocation()
  return <p data-testid="where">{loc.pathname + loc.search}</p>
}

const SARA: User = { id: 1, full_name: 'Sara', email: 's@x.io', theme: 'LIGHT', default_findings_filters: null }

function renderAt(path: string, user: User = SARA) {
  return render(
    <AuthContext.Provider value={{ user, loading: false, setUser: () => {}, logout: async () => {}, endSession: () => {}, exitState: null }}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route path="/projects/:projectId" element={<ProjectLayout />}>
            <Route index element={<DashboardPage />} />
            <Route path="findings" element={<FindingsPage />} />
          </Route>
        </Routes>
        <Where />
      </MemoryRouter>
    </AuthContext.Provider>,
  )
}

const noKeys: ProvidersOverview = {
  default_provider: null,
  notice: 'notice',
  providers: (['GEMINI', 'OPENAI', 'ANTHROPIC'] as const).map((p) => ({
    provider: p, label: p === 'GEMINI' ? 'Gemini' : p === 'OPENAI' ? 'OpenAI' : 'Anthropic', model: `${p.toLowerCase()}-model`,
    status: 'NOT_CONFIGURED' as const, key_last_four: null, is_default: false, verified_at: null, status_reason: null, base_url: null, user_configured: false,
  })),
}

beforeEach(() => {
  vi.mocked(providersApi.list).mockResolvedValue(noKeys)
  vi.mocked(projectsApi.get).mockResolvedValue(project)
  vi.mocked(findingsApi.list).mockResolvedValue(makePage([f1, f2]))
})
afterEach(() => vi.clearAllMocks())

describe('Findings (MK8.1)', () => {
  it('defaults to Open findings, Critical first', async () => {
    renderAt('/projects/7/findings')
    expect(await screen.findByText('Unsafe code execution')).toBeInTheDocument()
    expect(findingsApi.list).toHaveBeenCalledWith(7, undefined, { status: ['OPEN'], sort: 'severity', order: 'asc' })
    expect(screen.getByText('Showing 2 of 5 findings in Scan #2.')).toBeInTheDocument()
  })

  it("uses the user's default filters", async () => {
    renderAt('/projects/7/findings', {
      id: 1, full_name: 'S', email: 's@x.io', theme: 'LIGHT', default_findings_filters: { severity: ['HIGH'], status: [] },
    })
    await screen.findByText('Unsafe code execution')
    expect(findingsApi.list).toHaveBeenCalledWith(7, undefined, { severity: ['HIGH'], status: [], sort: 'severity', order: 'asc' })
  })

  it('reads filters from the URL and updates them', async () => {
    renderAt('/projects/7/findings?severity=CRITICAL&status=OPEN&scan=2')
    await screen.findByText('Unsafe code execution')
    expect(findingsApi.list).toHaveBeenLastCalledWith(7, 2, expect.objectContaining({ severity: ['CRITICAL'], status: ['OPEN'] }))
    await userEvent.selectOptions(screen.getByLabelText('File'), 'app/b.py')
    expect(screen.getByTestId('where')).toHaveTextContent('file=app%2Fb.py')
    expect(findingsApi.list).toHaveBeenLastCalledWith(7, 2, expect.objectContaining({ file: 'app/b.py' }))
    await userEvent.click(screen.getByRole('button', { name: 'Clear filters' }))
    expect(screen.getByTestId('where')).toHaveTextContent('/projects/7/findings?filtered=1&scan=2')
  })

  it('sorts by a column and reverses on a second click (E8.3)', async () => {
    renderAt('/projects/7/findings')
    await screen.findByText('Unsafe code execution')
    await userEvent.click(screen.getByRole('button', { name: /File:Line/ }))
    expect(findingsApi.list).toHaveBeenLastCalledWith(7, undefined, expect.objectContaining({ sort: 'file', order: 'asc' }))
    await userEvent.click(screen.getByRole('button', { name: /File:Line/ }))
    expect(findingsApi.list).toHaveBeenLastCalledWith(7, undefined, expect.objectContaining({ sort: 'file', order: 'desc' }))
  })

  it('shows an empty filtered result (E8.2)', async () => {
    vi.mocked(findingsApi.list).mockResolvedValue(makePage([]))
    renderAt('/projects/7/findings')
    expect(await screen.findByText('No findings match these filters.')).toBeInTheDocument()
  })

  it('opens finding details with code and history (MK8.2)', async () => {
    vi.mocked(findingsApi.detail).mockResolvedValue({
      ...f2, status: 'OPEN', analysers: ['SE_STANDARDS', 'STATIC'], rule_description: 'A function is too complex',
      default_severity: 'MEDIUM', last_scan_number: 2,
      evidence: { snippet: { start_line: 9, code: 'def run(x):\n    if x:\n        pass' }, complexity: 14, limit: 10 },
    })
    renderAt('/projects/7/findings')
    await userEvent.click(await screen.findByText('High cyclomatic complexity'))
    const drawer = await screen.findByRole('dialog', { name: 'Finding details' })
    expect(await within(drawer).findByText('Correlated: reported once by 2 analysers')).toBeInTheDocument()
    expect(within(drawer).getByText('Measured 14 · threshold 10')).toBeInTheDocument()
    expect(within(drawer).getByText('First reported in Scan #1 · still Open in Scan #2')).toBeInTheDocument()
    expect(within(drawer).getByText('if x:').closest('.ln')).toHaveClass('hl')
  })
})

// M4 is outside the M1, M5, M6 and M8 release: its UI is hidden and Request AI Fix does nothing.
describe('Request AI Fix while AI fixes are hidden', () => {
  it('keeps the selection button disabled and never loads providers', async () => {
    renderAt('/projects/7/findings')
    await screen.findByText('Unsafe code execution')
    await userEvent.click(screen.getByRole('checkbox', { name: 'Select CA-SEC-001 at app/a.py:2' }))
    const bar = screen.getByRole('region', { name: 'Selection' })
    const button = within(bar).getByRole('button', { name: 'Request AI Fix' })
    expect(button).toBeDisabled()
    expect(button).toHaveAttribute('title', 'AI fixes are not available in this version.')
    expect(within(bar).queryByRole('link', { name: /Add an API key/ })).not.toBeInTheDocument()
    await userEvent.click(button)
    expect(screen.queryByRole('dialog', { name: 'Request AI Fix' })).not.toBeInTheDocument()
    expect(providersApi.list).not.toHaveBeenCalled()
    expect(fixesApi.request).not.toHaveBeenCalled()
  })

  it('keeps the details button disabled', async () => {
    vi.mocked(findingsApi.detail).mockResolvedValue({
      ...f1, rule_description: 'Unsafe code execution', default_severity: 'CRITICAL', last_scan_number: 2,
      evidence: { snippet: { start_line: 1, code: 'x = 1\neval(x)' } },
    })
    renderAt('/projects/7/findings')
    await userEvent.click(await screen.findByText('Unsafe code execution'))
    const drawer = await screen.findByRole('dialog', { name: 'Finding details' })
    const button = await within(drawer).findByRole('button', { name: 'Request AI Fix' })
    expect(button).toBeDisabled()
    expect(within(drawer).getByText('AI fixes are not available in this version.')).toBeInTheDocument()
    await userEvent.click(button)
    expect(fixesApi.request).not.toHaveBeenCalled()
  })
})
