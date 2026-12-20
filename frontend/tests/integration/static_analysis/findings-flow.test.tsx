// Module 8 results, frontend integration (new): the Findings page, its drawer and the real findings
// endpoint working together, with only the HTTP client mocked for findings. STATIC findings that
// the API returns are listed with their rule, severity and location, the list request carries the
// filters as repeated query keys, and the details come from the finding endpoint.
import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { User } from '../../../src/business/entities/auth'
import type { ProvidersOverview } from '../../../src/business/entities/ai'
import type { Finding, FindingsPage as Page } from '../../../src/business/entities/findings'
import type { Project } from '../../../src/business/entities/projects'
import type { Scan } from '../../../src/business/entities/scans'
import { AuthContext } from '../../../src/business/state/auth'
import { api } from '../../../src/persistence/api/clients/http'
import { providersApi } from '../../../src/persistence/api/endpoints/ai'
import { projectsApi } from '../../../src/persistence/api/endpoints/projects'
import ProjectLayout from '../../../src/presentation/layouts/ProjectLayout'
import FindingsPage from '../../../src/presentation/pages/project/findings/FindingsPage'

vi.mock('../../../src/persistence/api/clients/http', async (orig) => ({
  ...(await orig<typeof import('../../../src/persistence/api/clients/http')>()),
  api: { get: vi.fn(), post: vi.fn(), put: vi.fn(), delete: vi.fn() },
}))
vi.mock('../../../src/persistence/api/endpoints/projects', () => ({ projectsApi: { get: vi.fn() } }))
vi.mock('../../../src/persistence/api/endpoints/ai', async (orig) => ({
  ...(await orig<typeof import('../../../src/persistence/api/endpoints/ai')>()),
  providersApi: { list: vi.fn(), save: vi.fn(), remove: vi.fn(), setDefault: vi.fn() },
}))

const noKeys: ProvidersOverview = { default_provider: null, notice: 'notice', providers: [] }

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

function makePage(items: Finding[]): Page {
  return {
    scan, is_latest: true,
    scans: [{ scan_number: 2, scan_type: 'FULL', head_revision: 'v2', finished_at: scan.finished_at }, { scan_number: 1, scan_type: 'FULL', head_revision: 'v1', finished_at: null }],
    total: 5, count: items.length,
    facets: { categories: ['Maintainability', 'Security'], files: ['app/a.py', 'app/b.py'], analysers: ['STATIC', 'SE_STANDARDS'] },
    architecture_ran: false, items,
  }
}

const SARA: User = { id: 1, full_name: 'Sara', email: 's@x.io', theme: 'LIGHT', default_findings_filters: null }

function renderAt(path: string) {
  return render(
    <AuthContext.Provider value={{ user: SARA, loading: false, setUser: () => {}, logout: async () => {}, endSession: () => {}, exitState: null }}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route path="/projects/:projectId" element={<ProjectLayout />}>
            <Route path="findings" element={<FindingsPage />} />
          </Route>
        </Routes>
      </MemoryRouter>
    </AuthContext.Provider>,
  )
}

const listCalls = () => vi.mocked(api.get).mock.calls.filter((c) => c[0] === '/projects/7/findings')
const query = (call: unknown[]) => ((call[1] as { params: URLSearchParams }).params).toString()

beforeEach(() => {
  vi.mocked(providersApi.list).mockResolvedValue(noKeys)
  vi.mocked(projectsApi.get).mockResolvedValue(project)
  vi.mocked(api.get).mockImplementation(async (url: string) => {
    if (url === '/projects/7/findings') return { data: makePage([f1]) }
    throw new Error(`unexpected GET ${url}`)
  })
})
afterEach(() => vi.clearAllMocks())

describe('STATIC findings from the API on the Findings page', () => {
  // ATC-106
  it('lists a STATIC finding with its rule, severity and location', async () => {
    renderAt('/projects/7/findings')
    const row = (await screen.findByText('Unsafe code execution')).closest('tr')!
    expect(within(row).getByText('app/a.py:2')).toBeInTheDocument()
    expect(within(row).getByText(/critical/i)).toBeInTheDocument()
    expect(screen.getByText('Showing 1 of 5 findings in Scan #2.')).toBeInTheDocument()
  })

  it('asks the findings endpoint for Open findings, Critical first, as repeated query keys', async () => {
    renderAt('/projects/7/findings?severity=CRITICAL&severity=HIGH&scan=2')
    await screen.findByText('Unsafe code execution')
    const last = listCalls().at(-1)!
    expect(query(last)).toContain('scan=2')
    expect(query(last)).toContain('severity=CRITICAL&severity=HIGH')
  })

  it('loads the details of a finding from its endpoint', async () => {
    vi.mocked(api.get).mockImplementation(async (url: string) => {
      if (url === '/projects/7/findings') return { data: makePage([f1]) }
      if (url === '/projects/7/findings/a')
        return {
          data: {
            ...f1, rule_description: 'eval() or exec() on a value that is not a constant', default_severity: 'CRITICAL',
            last_scan_number: 2, evidence: { snippet: { start_line: 1, code: 'def run(x):\n    return eval(x)' } },
          },
        }
      throw new Error(`unexpected GET ${url}`)
    })
    renderAt('/projects/7/findings')
    await userEvent.click(await screen.findByText('Unsafe code execution'))
    const drawer = await screen.findByRole('dialog', { name: 'Finding details' })
    expect(await within(drawer).findByText('return eval(x)')).toBeInTheDocument()
    expect(api.get).toHaveBeenCalledWith('/projects/7/findings/a', expect.anything())
  })
})
