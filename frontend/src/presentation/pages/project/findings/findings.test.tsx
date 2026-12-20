import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes, useLocation } from 'react-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { User } from '../../../../business/entities/auth'
import type { ProvidersOverview } from '../../../../business/entities/ai'
import { fixesApi, providersApi } from '../../../../persistence/api/endpoints/ai'
import type { Dashboard, Finding, FindingsPage as Page } from '../../../../business/entities/findings'
import { findingsApi } from '../../../../persistence/api/endpoints/findings'
import type { Project } from '../../../../business/entities/projects'
import { projectsApi } from '../../../../persistence/api/endpoints/projects'
import type { Scan } from '../../../../business/entities/scans'
import { AuthContext } from '../../../../business/state/auth'
import ProjectLayout from '../../../layouts/ProjectLayout'
import DashboardPage from '../DashboardPage'
import FindingsPage from './FindingsPage'

vi.mock('../../../../persistence/api/endpoints/projects', () => ({ projectsApi: { get: vi.fn() } }))
vi.mock('../../../../persistence/api/endpoints/ai', async (orig) => ({
  ...(await orig<typeof import('../../../../persistence/api/endpoints/ai')>()),
  providersApi: { list: vi.fn(), save: vi.fn(), remove: vi.fn(), setDefault: vi.fn() },
  fixesApi: { list: vi.fn(), request: vi.fn(), regenerate: vi.fn(), reject: vi.fn() },
}))
vi.mock('../../../../persistence/api/endpoints/scans', async (orig) => ({
  ...(await orig<typeof import('../../../../persistence/api/endpoints/scans')>()),
  scansApi: { options: vi.fn(), start: vi.fn(), current: vi.fn(), history: vi.fn() },
}))
vi.mock('../../../../persistence/api/endpoints/findings', async (orig) => ({
  ...(await orig<typeof import('../../../../persistence/api/endpoints/findings')>()),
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
const withKeys: ProvidersOverview = {
  ...noKeys,
  default_provider: 'OPENAI',
  providers: noKeys.providers.map((p) =>
    p.provider === 'ANTHROPIC' ? p : { ...p, status: 'VERIFIED' as const, key_last_four: 'abcd', is_default: p.provider === 'OPENAI' },
  ),
}

beforeEach(() => {
  vi.mocked(providersApi.list).mockResolvedValue(noKeys)
  vi.mocked(projectsApi.get).mockResolvedValue(project)
  vi.mocked(findingsApi.list).mockResolvedValue(makePage([f1, f2]))
})
afterEach(() => vi.clearAllMocks())

describe('Dashboard (MK6.1)', () => {
  const dashboard: Dashboard = {
    latest_scan: scan, latest_completed_scan_number: 2,
    open_by_severity: { CRITICAL: 1, HIGH: 0, MEDIUM: 0, LOW: 1 },
    open_by_analyser: { STATIC: 1, ML: 0, ARCHITECTURE: 0, SE_STANDARDS: 1 },
    changes: { scan_number: 2, compared_with: { scan_number: 1, scan_type: 'FULL' }, new: 1, fixed: 3 },
    recent_scans: [scan], active_scan: null,
  }

  it('shows the latest scan, counts, changes and recent scans', async () => {
    vi.mocked(findingsApi.dashboard).mockResolvedValue(dashboard)
    renderAt('/projects/7')
    expect(await screen.findByText('Scan #2')).toBeInTheDocument()
    expect(screen.getByText('Compared with', { exact: false })).toHaveTextContent('Scan #2 compared with Scan #1 (Full)')
    expect(screen.getByText('−3')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'View Findings' })).toHaveAttribute('href', '/projects/7/findings?scan=2')
    // E6.4: a severity count opens Findings filtered to it.
    expect(screen.getByRole('link', { name: '1 open critical findings' })).toHaveAttribute(
      'href', '/projects/7/findings?severity=CRITICAL&status=OPEN',
    )
    expect(screen.getByRole('link', { name: 'View all scans →' })).toHaveAttribute('href', '/projects/7/scans?tab=history')
    // Only the Static Analysis Engine (M8) row of the analyser summary is visible.
    expect(screen.getByText('Static Analysis')).toBeVisible()
    for (const name of ['ML Classifier', 'Architecture Conformance', 'SE Standards'])
      expect(screen.getByText(name)).not.toBeVisible()
  })

  it('offers Start Scan when there are no scans (E6.2)', async () => {
    vi.mocked(findingsApi.dashboard).mockResolvedValue({
      ...dashboard, latest_scan: null, latest_completed_scan_number: null, changes: null, recent_scans: [],
    })
    renderAt('/projects/7')
    expect(await screen.findByText('No scans yet')).toBeInTheDocument()
    expect(screen.getAllByRole('button', { name: 'Start Scan' })).toHaveLength(2)
  })

  it('links to a running scan (E6.3)', async () => {
    vi.mocked(findingsApi.dashboard).mockResolvedValue({ ...dashboard, active_scan: { ...scan, scan_number: 3, status: 'RUNNING' } })
    renderAt('/projects/7')
    expect(await screen.findByRole('link', { name: 'View progress' })).toHaveAttribute('href', '/projects/7/scans')
  })
})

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

  it('ignores a finding and reopens one', async () => {
    vi.mocked(findingsApi.setStatus).mockResolvedValue({ message: '1 finding ignored.' })
    renderAt('/projects/7/findings')
    await screen.findByText('Unsafe code execution')
    await userEvent.click(screen.getByRole('button', { name: 'Ignore' }))
    expect(findingsApi.setStatus).toHaveBeenCalledWith(7, ['a'], 'IGNORED')
    expect(await screen.findByText('1 finding ignored.')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Reopen' }))
    expect(findingsApi.setStatus).toHaveBeenLastCalledWith(7, ['b'], 'OPEN')
  })

  it('shows the selection bar; AI fixes need a provider key (E8.6, E8.11)', async () => {
    renderAt('/projects/7/findings')
    await screen.findByText('Unsafe code execution')
    await userEvent.click(screen.getByRole('checkbox', { name: 'Select CA-SEC-001 at app/a.py:2' }))
    const bar = screen.getByRole('region', { name: 'Selection' })
    expect(within(bar).getByText('1 selected')).toBeInTheDocument()
    expect(within(bar).getByRole('button', { name: 'Request AI Fix' })).toBeDisabled()
    expect(within(bar).getByRole('link', { name: /Add an API key/ })).toHaveAttribute('href', '/settings/ai-providers')
    expect(within(bar).getByRole('button', { name: 'Ignore Selected' })).toBeInTheDocument()
    // A mixed selection (Open + Ignored) offers neither bulk action.
    await userEvent.click(screen.getByRole('checkbox', { name: 'Select CA-SE-005 at app/b.py:10' }))
    expect(within(bar).queryByRole('button', { name: 'Ignore Selected' })).not.toBeInTheDocument()
  })

  it('requests AI fixes with a chosen verified provider (FR8.8, FR8.15)', async () => {
    vi.mocked(providersApi.list).mockResolvedValue(withKeys)
    vi.mocked(fixesApi.request).mockResolvedValue({ scan_number: 2, scan_is_current: true, items: [] })
    renderAt('/projects/7/findings')
    await screen.findByText('Unsafe code execution')
    await userEvent.click(screen.getByRole('checkbox', { name: 'Select CA-SEC-001 at app/a.py:2' }))
    const bar = screen.getByRole('region', { name: 'Selection' })
    await userEvent.click(within(bar).getByRole('button', { name: 'Request AI Fix' }))
    const dialog = screen.getByRole('dialog', { name: 'Request AI Fix' })
    const select = within(dialog).getByLabelText('Provider') as HTMLSelectElement
    expect(select.value).toBe('OPENAI') // the default is preselected
    expect([...select.options].map((o) => o.value)).toEqual(['GEMINI', 'OPENAI']) // verified only
    expect(within(dialog).getByText(/Your whole repository is never sent/)).toBeInTheDocument()
    await userEvent.selectOptions(select, 'GEMINI')
    await userEvent.click(within(dialog).getByRole('button', { name: 'Request Fixes' }))
    expect(fixesApi.request).toHaveBeenCalledWith(7, ['a'], 'GEMINI')
    expect(await screen.findByTestId('where')).toHaveTextContent('/projects/7/fixes')
  })

  it('blocks AI fixes for Ignored findings', async () => {
    vi.mocked(providersApi.list).mockResolvedValue(withKeys)
    renderAt('/projects/7/findings')
    await screen.findByText('Unsafe code execution')
    await userEvent.click(screen.getByRole('checkbox', { name: 'Select CA-SE-005 at app/b.py:10' }))
    const bar = screen.getByRole('region', { name: 'Selection' })
    expect(within(bar).getByRole('button', { name: 'Request AI Fix' })).toBeDisabled()
    expect(within(bar).getByText('Only Open findings can be fixed.')).toBeInTheDocument()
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

  it('shows the classifier evidence for an ML finding (FR14.4)', async () => {
    vi.mocked(findingsApi.detail).mockResolvedValue({
      ...f2, rule_id: 'CA-ML-002', rule_name: 'Boundary error', analysers: ['ML'], status: 'OPEN',
      rule_description: 'Off-by-one', default_severity: 'HIGH', last_scan_number: 2, confidence: 0.91,
      message: 'Boundary error predicted in last (91% confidence).',
      evidence: {
        snippet: { start_line: 9, code: 'def last(items):\n    return items[len(items)]' },
        function: 'last', threshold: 0.72, model_version: 'v1',
        top_predictions: [{ category: 'Boundary error', confidence: 0.91 }, { category: 'No defect', confidence: 0.05 }],
      },
    })
    renderAt('/projects/7/findings')
    await userEvent.click(await screen.findByText('High cyclomatic complexity'))
    const drawer = await screen.findByRole('dialog', { name: 'Finding details' })
    expect(await within(drawer).findByText('Function: last')).toBeInTheDocument()
    expect(within(drawer).getByText('Model scores: Boundary error 0.91, No defect 0.05')).toBeInTheDocument()
    expect(within(drawer).getByText('Reported at confidence 0.72 or above · model v1')).toBeInTheDocument()
    expect(within(drawer).getByText('Confidence 0.91')).toBeInTheDocument()
  })

  it('exports with the current filters; architecture needs its check (E8.9, E8.10)', async () => {
    vi.mocked(findingsApi.export).mockResolvedValue({ blob: new Blob(['x']), name: 'f.csv' })
    renderAt('/projects/7/findings')
    await screen.findByText('Unsafe code execution')
    await userEvent.click(screen.getByRole('button', { name: /Export/ }))
    const menu = screen.getByRole('dialog', { name: 'Export' })
    // The architecture-conformance report (M11) stays mounted but hidden.
    expect(within(menu).queryByRole('radio', { name: /Architecture-conformance report/ })).not.toBeInTheDocument()
    const architecture = within(menu).getByLabelText(/Architecture-conformance report/)
    expect(architecture).toBeDisabled()
    expect(architecture).not.toBeVisible()
    expect(within(menu).getByRole('radio', { name: /Code-quality report/ })).toBeVisible()
    await userEvent.click(within(menu).getByRole('radio', { name: 'JSON' }))
    await userEvent.click(within(menu).getByRole('button', { name: 'Download' }))
    expect(findingsApi.export).toHaveBeenCalledWith(7, 'findings', 'json', 2, { status: ['OPEN'], sort: 'severity', order: 'asc' })
  })

  it('offers Retry when an export fails', async () => {
    vi.mocked(findingsApi.export).mockRejectedValue(new Error('x'))
    renderAt('/projects/7/findings')
    await screen.findByText('Unsafe code execution')
    await userEvent.click(screen.getByRole('button', { name: /Export/ }))
    await userEvent.click(screen.getByRole('button', { name: 'Download' }))
    expect(await screen.findByRole('alert')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Retry' })).toBeInTheDocument()
  })
})
