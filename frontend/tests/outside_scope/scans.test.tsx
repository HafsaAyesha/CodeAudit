// Outside the 30% scope: Module 7 Scan Orchestrator pages. Moved from src/presentation/pages/project/scans/scans.test.tsx.
import { act, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { Project } from '../../src/business/entities/projects'
import { projectsApi } from '../../src/persistence/api/endpoints/projects'
import type { Scan, ScanOptions } from '../../src/business/entities/scans'
import { scansApi } from '../../src/persistence/api/endpoints/scans'
import { githubApi } from '../../src/persistence/api/endpoints/repositories'
import ProjectLayout from '../../src/presentation/layouts/ProjectLayout'
import ScansPage from '../../src/presentation/pages/project/scans/ScansPage'
import { POLL_MS } from '../../src/presentation/pages/project/scans/CurrentScanTab'

vi.mock('../../src/persistence/api/endpoints/projects', () => ({ projectsApi: { get: vi.fn() } }))
vi.mock('../../src/persistence/api/endpoints/repositories', () => ({ githubApi: { branches: vi.fn() } }))
vi.mock('../../src/persistence/api/endpoints/scans', async (orig) => ({
  ...(await orig<typeof import('../../src/persistence/api/endpoints/scans')>()),
  scansApi: { options: vi.fn(), start: vi.fn(), run: vi.fn(), current: vi.fn(), history: vi.fn(), pullRequests: vi.fn() },
}))

const project: Project = {
  id: 7, name: 'inventory-api', source_type: 'LOCAL', github_repo_full_name: null, branch: null,
  local_repository_id: 3, local_repository_name: 'legacy-billing', local_version: 2,
  local_uploaded_at: '2026-10-18T10:00:00Z', created_at: '', updated_at: '', last_scan: null,
  open_findings: { CRITICAL: 0, HIGH: 0, MEDIUM: 0, LOW: 0 }, has_active_work: false,
}

const options: ScanOptions = {
  analysers: [
    { id: 'STATIC', name: 'Static Analysis', enabled: true, available: true, unavailable_reason: null },
    { id: 'ML', name: 'ML Classifier', enabled: true, available: false, unavailable_reason: 'No trained model is installed.' },
    { id: 'ARCHITECTURE', name: 'Architecture Conformance', enabled: true, available: true, unavailable_reason: null },
    { id: 'SE_STANDARDS', name: 'SE Standards', enabled: false, available: true, unavailable_reason: null },
  ],
  diff_aware_supported: false,
  pr_comments_enabled: false,
  has_layers: false,
  active_scan: false,
}

function makeScan(over: Partial<Scan> = {}): Scan {
  return {
    id: 1, diff: null, scan_number: 1, scan_type: 'FULL', diff_mode: null, pr_number: null, base_revision: null,
    head_revision: 'v2', source_context: 'local:3', selected_analysers: ['STATIC'],
    status: 'RUNNING', current_stage: 'ANALYSING', failure_reason: null, warnings: [],
    changed_file_count: null, summary: null, queued_at: '2026-10-20T10:00:00Z',
    started_at: '2026-10-20T10:00:01Z', finished_at: null,
    analyser_runs: [
      { analyser: 'STATIC', status: 'DONE', duration_ms: 41000, error_message: null },
      { analyser: 'ARCHITECTURE', status: 'RUNNING', duration_ms: null, error_message: null },
    ],
    ...over,
  }
}

const done = makeScan({
  status: 'COMPLETED_WITH_WARNINGS', current_stage: null, finished_at: '2026-10-20T10:03:42Z',
  warnings: [{ type: 'PARSE_FAILED', file: 'app/x.py', message: 'app/x.py could not be parsed (line 3).' }],
  summary: {
    reported: 5, open: 5, by_severity: { CRITICAL: 1, HIGH: 2, MEDIUM: 1, LOW: 1 }, by_analyser: { STATIC: 5 },
    new: 5, reopened: 0, fixed: 2, parsed_files: 12, unparsable_files: 1,
  },
  analyser_runs: [
    { analyser: 'STATIC', status: 'DONE', duration_ms: 41000, error_message: null },
    { analyser: 'ARCHITECTURE', status: 'FAILED', duration_ms: 3000, error_message: 'boom' },
  ],
})

function renderAt(path: string) {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <Routes>
        <Route path="/projects/:projectId" element={<ProjectLayout />}>
          <Route path="scans" element={<ScansPage />} />
          <Route path="findings" element={<p>Findings page</p>} />
          <Route index element={<p>Dashboard page</p>} />
        </Route>
      </Routes>
    </MemoryRouter>,
  )
}

beforeEach(() => {
  vi.mocked(projectsApi.get).mockResolvedValue(project)
  vi.mocked(scansApi.options).mockResolvedValue(options)
  vi.mocked(scansApi.current).mockResolvedValue(null)
  vi.mocked(scansApi.history).mockResolvedValue([])
  vi.mocked(scansApi.run).mockRejectedValue(new Error('409: a worker runs scans'))
})
afterEach(() => {
  vi.useRealTimers()
  vi.clearAllMocks()
})

describe('Start scan dialog (MK6.2)', () => {
  it('ticks enabled, available analysers and lists only enabled ones', async () => {
    renderAt('/projects/7')
    await userEvent.click(await screen.findByRole('button', { name: 'Start Scan' }))
    const dialog = await screen.findByRole('dialog')
    expect(await within(dialog).findByRole('checkbox', { name: /Static Analysis/ })).toBeChecked()
    // Only the Static Analysis Engine (M8) is offered while the UI is scoped to M1, M5, M6 and M8.
    expect(within(dialog).getAllByRole('checkbox')).toHaveLength(1)
    expect(within(dialog).queryByText(/ML Classifier/)).not.toBeInTheDocument()
    expect(within(dialog).queryByText(/Architecture/)).not.toBeInTheDocument()
    expect(within(dialog).queryByText('SE Standards')).not.toBeInTheDocument()
    // Local projects: Full only (E6.5).
    expect(within(dialog).queryByRole('button', { name: 'Diff-aware' })).not.toBeInTheDocument()
    expect(within(dialog).getByText(/available for GitHub projects only/)).toBeInTheDocument()
    // E6.9 does not apply: Architecture is not offered, so the no-layers note is not shown.
    expect(within(dialog).queryByText('Only module dependency cycles will be checked.')).not.toBeInTheDocument()
  })

  it('requires at least one module (E6.8)', async () => {
    renderAt('/projects/7')
    await userEvent.click(await screen.findByRole('button', { name: 'Start Scan' }))
    const dialog = await screen.findByRole('dialog')
    await userEvent.click(await within(dialog).findByRole('checkbox', { name: /Static Analysis/ }))
    expect(within(dialog).getByText('Select at least one analysis module.')).toBeInTheDocument()
    expect(within(dialog).getByRole('button', { name: 'Start Scan' })).toBeDisabled()
  })

  it('starts the scan and opens Current Scan (E6.10)', async () => {
    vi.mocked(scansApi.start).mockResolvedValue(makeScan({ status: 'QUEUED', current_stage: null }))
    vi.mocked(scansApi.current).mockResolvedValue(makeScan({ status: 'QUEUED', current_stage: null, started_at: null }))
    renderAt('/projects/7')
    await userEvent.click(await screen.findByRole('button', { name: 'Start Scan' }))
    const dialog = await screen.findByRole('dialog')
    await within(dialog).findByRole('checkbox', { name: /Static Analysis/ })
    await userEvent.click(within(dialog).getByRole('button', { name: 'Start Scan' }))
    expect(scansApi.start).toHaveBeenCalledWith(7, { scan_type: 'FULL', analysers: ['STATIC'] })
    // The queued scan is handed to the server to run, once (a server with a worker answers 409).
    await waitFor(() => expect(scansApi.run).toHaveBeenCalledWith(7, 1))
    expect(scansApi.run).toHaveBeenCalledTimes(1)
    expect(await screen.findByRole('heading', { name: /Scan #1 · Full/ })).toBeInTheDocument()
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Start Scan' })).toBeDisabled()
  })

  it('shows the server error', async () => {
    vi.mocked(scansApi.start).mockRejectedValue(
      Object.assign(new Error('x'), { isAxiosError: true }),
    )
    renderAt('/projects/7')
    await userEvent.click(await screen.findByRole('button', { name: 'Start Scan' }))
    const dialog = await screen.findByRole('dialog')
    await within(dialog).findByRole('checkbox', { name: /Static Analysis/ })
    await userEvent.click(within(dialog).getByRole('button', { name: 'Start Scan' }))
    expect(await within(dialog).findByRole('alert')).toBeInTheDocument()
  })
})

describe('Diff-aware scans (MK6.2)', () => {
  const ghProject: Project = {
    ...project, source_type: 'GITHUB', github_repo_full_name: 'acme-labs/payments-service', branch: 'main',
    local_repository_id: null, local_repository_name: null, local_version: null, local_uploaded_at: null,
  }
  beforeEach(() => {
    vi.mocked(projectsApi.get).mockResolvedValue(ghProject)
    vi.mocked(scansApi.options).mockResolvedValue({ ...options, diff_aware_supported: true, pr_comments_enabled: true })
    vi.mocked(githubApi.branches).mockResolvedValue(['main', 'feature/refunds'])
  })

  async function openDiff() {
    renderAt('/projects/7')
    await userEvent.click(await screen.findByRole('button', { name: 'Start Scan' }))
    const dialog = await screen.findByRole('dialog')
    await userEvent.click(await within(dialog).findByRole('button', { name: 'Diff-aware' }))
    return dialog
  }

  it('FE-4: says where to turn PR comments on when they are off', async () => {
    vi.mocked(scansApi.options).mockResolvedValue({ ...options, diff_aware_supported: true, pr_comments_enabled: false })
    vi.mocked(scansApi.pullRequests).mockResolvedValue([
      { number: 42, title: 'Add refund endpoint', author: 'sara', head_ref: 'feature/refunds', base_ref: 'main', updated_at: null },
    ])
    const dialog = await openDiff()
    expect(
      await within(dialog).findByText('PR comments are off. Turn them on in Project settings, Exclusions and PR Comments.'),
    ).toBeInTheDocument()
    expect(within(dialog).queryByText('PR comments will be posted for this Pull Request.')).not.toBeInTheDocument()
  })

  it('starts a Pull Request scan and says comments will be posted', async () => {
    vi.mocked(scansApi.pullRequests).mockResolvedValue([
      { number: 42, title: 'Add refund endpoint', author: 'sara', head_ref: 'feature/refunds', base_ref: 'main', updated_at: null },
    ])
    vi.mocked(scansApi.start).mockResolvedValue(makeScan({ status: 'QUEUED' }))
    const dialog = await openDiff()
    expect(await within(dialog).findByRole('combobox', { name: 'Pull Request' })).toHaveTextContent('#42 Add refund endpoint')
    expect(within(dialog).getByText('PR comments will be posted for this Pull Request.')).toBeInTheDocument()
    await userEvent.click(within(dialog).getByRole('button', { name: 'Start Scan' }))
    expect(scansApi.start).toHaveBeenCalledWith(7, {
      scan_type: 'DIFF_AWARE', analysers: ['STATIC'], diff_mode: 'PULL_REQUEST', pr_number: 42,
    })
  })

  it('says when there are no open Pull Requests (E6.6)', async () => {
    vi.mocked(scansApi.pullRequests).mockResolvedValue([])
    const dialog = await openDiff()
    expect(await within(dialog).findByText(/No open Pull Requests into/)).toHaveTextContent('No open Pull Requests into main')
    expect(within(dialog).getByRole('button', { name: 'Start Scan' })).toBeDisabled()
  })

  it('reloads the Pull Requests on Refresh', async () => {
    vi.mocked(scansApi.pullRequests).mockResolvedValueOnce([]).mockResolvedValueOnce([
      { number: 7, title: 'CSV export', author: 'sara', head_ref: 'feature/csv', base_ref: 'main', updated_at: null },
    ])
    const dialog = await openDiff()
    await within(dialog).findByText(/No open Pull Requests into/)
    await userEvent.click(within(dialog).getByRole('button', { name: 'Refresh' }))
    expect(await within(dialog).findByRole('combobox', { name: 'Pull Request' })).toHaveTextContent('#7 CSV export')
    expect(within(dialog).getByRole('button', { name: 'Start Scan' })).toBeEnabled()
  })

  it('lists the branches as Base and Head and starts a Revisions scan (FR6.12)', async () => {
    vi.mocked(scansApi.pullRequests).mockResolvedValue([])
    vi.mocked(scansApi.start).mockResolvedValue(makeScan({ status: 'QUEUED' }))
    const dialog = await openDiff()
    await userEvent.click(within(dialog).getByRole('radio', { name: 'Revisions' }))
    const base = await within(dialog).findByRole('combobox', { name: 'Base' })
    const head = within(dialog).getByRole('combobox', { name: 'Head' })
    expect(base).toHaveValue('main')
    expect(head).toHaveValue('feature/refunds')
    expect(within(base).getAllByRole('option').map((o) => o.textContent)).toEqual(['main', 'feature/refunds', 'Commit SHA…'])
    await userEvent.click(within(dialog).getByRole('button', { name: 'Start Scan' }))
    expect(scansApi.start).toHaveBeenCalledWith(7, {
      scan_type: 'DIFF_AWARE', analysers: ['STATIC'], diff_mode: 'REVISIONS', base: 'main', head: 'feature/refunds',
    })
  })

  it('base and head must differ (E6.7)', async () => {
    vi.mocked(scansApi.pullRequests).mockResolvedValue([])
    const dialog = await openDiff()
    await userEvent.click(within(dialog).getByRole('radio', { name: 'Revisions' }))
    await userEvent.selectOptions(await within(dialog).findByRole('combobox', { name: 'Head' }), 'main')
    expect(within(dialog).getByText('Base and head must be different.')).toBeInTheDocument()
    expect(within(dialog).getByRole('button', { name: 'Start Scan' })).toBeDisabled()
  })

  it('accepts a commit SHA instead of a branch', async () => {
    vi.mocked(scansApi.pullRequests).mockResolvedValue([])
    vi.mocked(scansApi.start).mockResolvedValue(makeScan({ status: 'QUEUED' }))
    const dialog = await openDiff()
    await userEvent.click(within(dialog).getByRole('radio', { name: 'Revisions' }))
    await userEvent.selectOptions(await within(dialog).findByRole('combobox', { name: 'Head' }), 'Commit SHA…')
    expect(within(dialog).getByRole('button', { name: 'Start Scan' })).toBeDisabled()
    await userEvent.type(within(dialog).getByRole('textbox', { name: 'Head commit' }), 'b81d672')
    await userEvent.click(within(dialog).getByRole('button', { name: 'Start Scan' }))
    expect(scansApi.start).toHaveBeenCalledWith(7, {
      scan_type: 'DIFF_AWARE', analysers: ['STATIC'], diff_mode: 'REVISIONS', base: 'main', head: 'b81d672',
    })
  })

  it('says why branches could not be loaded and falls back to typing them', async () => {
    vi.mocked(scansApi.pullRequests).mockResolvedValue([])
    vi.mocked(githubApi.branches).mockRejectedValue(new Error('down'))
    const dialog = await openDiff()
    await userEvent.click(within(dialog).getByRole('radio', { name: 'Revisions' }))
    expect(await within(dialog).findByText(/Branches could not be loaded/)).toBeInTheDocument()
    expect(within(dialog).getByRole('textbox', { name: 'Base' })).toHaveValue('main')
    await userEvent.type(within(dialog).getByRole('textbox', { name: 'Head' }), 'feature/refunds')
    expect(within(dialog).getByRole('button', { name: 'Start Scan' })).toBeEnabled()
  })
})

describe('Current scan (MK7.1)', () => {
  it('shows an empty state before the first scan', async () => {
    renderAt('/projects/7/scans')
    expect(await screen.findByText('No scans yet')).toBeInTheDocument()
  })

  it('shows progress and polls until the scan ends', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    vi.mocked(scansApi.current).mockResolvedValueOnce(makeScan()).mockResolvedValue(done)
    renderAt('/projects/7/scans')
    expect((await screen.findAllByText('Running'))[0]).toHaveClass('s-run')
    expect(screen.getByText('Analysing').closest('.step')).toHaveClass('now')
    expect(screen.getByText('You can leave this page. The scan keeps running.')).toBeInTheDocument()
    await act(async () => {
      await vi.advanceTimersByTimeAsync(5000)
    })
    expect(await screen.findByText('Completed with warnings')).toBeInTheDocument()
    expect(screen.getByText('Warnings (1)')).toBeInTheDocument()
    expect(screen.getByText('app/x.py could not be parsed (line 3).')).toBeInTheDocument()
    // Hidden analysers (here Architecture, which failed) are left out of the table.
    expect(screen.queryByText('Architecture Conformance')).not.toBeInTheDocument()
    expect(screen.queryByText('Failed')).not.toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'View Findings' })).toHaveAttribute('href', '/projects/7/findings?scan=1')
    expect(projectsApi.get).toHaveBeenCalledTimes(2) // header refreshed when the scan ended
  })

  it('shows a GitHub failure reason on the next poll', async () => {
    // REL-4: a failure is visible within 10 seconds, so one poll must come sooner.
    expect(POLL_MS).toBeLessThanOrEqual(10000)
    vi.useFakeTimers({ shouldAdvanceTime: true })
    const reason = 'GitHub error: GitHub could not download the repository (HTTP 503).'
    vi.mocked(scansApi.current)
      .mockResolvedValueOnce(makeScan({ current_stage: 'PREPARING_SNAPSHOT', analyser_runs: [] }))
      .mockResolvedValue(
        makeScan({
          status: 'FAILED', current_stage: 'PREPARING_SNAPSHOT', failure_reason: reason,
          finished_at: '2026-10-20T10:00:09Z', analyser_runs: [],
        }),
      )
    renderAt('/projects/7/scans')
    expect(await screen.findByText('Fetching')).toBeInTheDocument()
    expect(screen.queryByText(/could not download/)).not.toBeInTheDocument()
    await act(async () => {
      await vi.advanceTimersByTimeAsync(POLL_MS)
    })
    expect(await screen.findByText(`Scan failed: ${reason} Finding statuses are unchanged.`)).toBeInTheDocument()
    expect(screen.getByText('Fetching').closest('.step')).toHaveClass('failed')
    expect(scansApi.current).toHaveBeenCalledTimes(2)
  })

  it('shows why a scan failed', async () => {
    vi.mocked(scansApi.current).mockResolvedValue(
      makeScan({ status: 'FAILED', current_stage: 'ANALYSING', failure_reason: 'Exceeded the 30-minute limit.', finished_at: '2026-10-20T10:30:01Z' }),
    )
    renderAt('/projects/7/scans')
    expect(await screen.findByText(/Exceeded the 30-minute limit\./)).toBeInTheDocument()
    expect(screen.getByText(/Finding statuses are unchanged/)).toBeInTheDocument()
    expect(screen.queryByRole('link', { name: 'View Findings' })).not.toBeInTheDocument()
  })
})

describe('Scan history (MK7.2)', () => {
  it('lists scans and filters by type and status', async () => {
    vi.mocked(scansApi.history).mockResolvedValue([
      { ...done, id: 2, scan_number: 2 },
      makeScan({ status: 'FAILED', failure_reason: 'No Python file could be parsed.', current_stage: 'INDEXING', finished_at: '2026-10-20T10:00:05Z' }),
    ])
    renderAt('/projects/7/scans?tab=history')
    expect(await screen.findByText('#2')).toBeInTheDocument()
    expect(screen.getByText('No Python file could be parsed.')).toBeInTheDocument()
    expect(screen.getByText('−2')).toBeInTheDocument()
    expect(screen.getAllByRole('link', { name: 'View Findings' })).toHaveLength(1)

    await userEvent.click(screen.getByRole('button', { name: 'Full' }))
    expect(scansApi.history).toHaveBeenLastCalledWith(7, { scan_type: 'FULL' })
    await userEvent.selectOptions(screen.getByLabelText('Status'), 'FAILED')
    expect(scansApi.history).toHaveBeenLastCalledWith(7, { scan_type: 'FULL', status: 'FAILED' })
  })
})
