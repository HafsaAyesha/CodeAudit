// Module 6 functional tests: the Local Repositories tab (MK3.3).
// Moved from src/presentation/pages/settings/LocalReposTab.test.tsx.
import { act, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { AxiosError, AxiosHeaders } from 'axios'
import { MemoryRouter } from 'react-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import type { LocalRepo, RepoVersion } from '../../../src/business/entities/repositories'
import { localReposApi } from '../../../src/persistence/api/endpoints/repositories'
import { usedBy } from '../../../src/presentation/components/format'
import LocalReposTab from '../../../src/presentation/pages/settings/LocalReposTab'

vi.mock('../../../src/persistence/api/endpoints/repositories', () => ({
  localReposApi: { list: vi.fn(), upload: vi.fn(), uploadVersion: vi.fn(), remove: vi.fn() },
}))

const version = (n: number, scans: number[]): RepoVersion => ({
  version_number: n,
  archive_size_bytes: 8 * 1024 * 1024,
  extracted_size_bytes: 9 * 1024 * 1024,
  python_file_count: 212,
  uploaded_at: `2026-10-0${n}T10:00:00Z`,
  scan_numbers: scans,
})
const inventory: LocalRepo = {
  id: 1,
  name: 'inventory-api',
  latest_version: 2,
  created_at: '2026-10-01T10:00:00Z',
  linked_project: 'inventory-api',
  current: version(2, [3, 4]),
  versions: [version(2, [3, 4]), version(1, [1, 2])],
}
const billing: LocalRepo = {
  id: 2,
  name: 'legacy-billing',
  latest_version: 1,
  created_at: '2026-10-05T10:00:00Z',
  linked_project: null,
  current: version(1, []),
  versions: [version(1, [])],
}

function apiError(status: number, detail: object) {
  const headers = new AxiosHeaders()
  return new AxiosError('err', String(status), { headers }, null, {
    status,
    statusText: '',
    headers: {},
    config: { headers },
    data: { detail },
  })
}

/** A promise the test settles, and the progress callback the component passed. */
function controlled<T>() {
  let resolve!: (value: T) => void
  let reject!: (reason: unknown) => void
  const promise = new Promise<T>((res, rej) => {
    resolve = res
    reject = rej
  })
  const call: { progress: (fraction: number) => void } = { progress: () => {} }
  return { promise, resolve, reject, call }
}

const zip = (name = 'legacy-billing.zip') => new File(['PK'], name, { type: 'application/zip' })
const NO_PYTHON = 'This archive contains no Python files.'
const rejected = () => apiError(422, { code: 'archive_rejected', message: NO_PYTHON })

function versionInput(repoName: string) {
  const row = screen.getByRole('button', { name: new RegExp(repoName) }).closest('tr')!
  return { row, input: row.querySelector('input[type="file"]') as HTMLInputElement }
}

function renderTab() {
  return render(
    <MemoryRouter>
      <LocalReposTab />
    </MemoryRouter>,
  )
}

beforeEach(() => {
  vi.resetAllMocks()
})

describe('Local repositories tab (MK3.3)', () => {
  it('lists the repositories with their details and linked project (FR3.16)', async () => {
    vi.mocked(localReposApi.list).mockResolvedValue([inventory, billing])
    renderTab()
    const row = (await screen.findByRole('button', { name: /inventory-api/ })).closest('tr')!
    expect(within(row).getByText('v2')).toBeInTheDocument()
    expect(within(row).getByText('212')).toBeInTheDocument()
    expect(within(row).getByText('inventory-api', { selector: 'td' })).toBeInTheDocument()
    expect(screen.getByText('Not linked')).toBeInTheDocument()
  })

  it('offers Create Project only for an unlinked repository, with it preselected (FR3.15)', async () => {
    vi.mocked(localReposApi.list).mockResolvedValue([inventory, billing])
    renderTab()
    await screen.findByText('Not linked')
    const links = screen.getAllByRole('link', { name: 'Create Project' })
    expect(links).toHaveLength(1)
    expect(links[0]).toHaveAttribute('href', '/projects/new?source=local&local=2')
  })

  it('shows the scans that used each version (FR3.20)', async () => {
    vi.mocked(localReposApi.list).mockResolvedValue([inventory])
    renderTab()
    const user = userEvent.setup()
    await user.click(await screen.findByRole('button', { name: /inventory-api/ }))
    expect(screen.getByText('Scans #3–#4')).toBeInTheDocument()
    expect(screen.getByText('Scans #1–#2')).toBeInTheDocument()
    expect(screen.getByText('Current')).toBeInTheDocument()
  })

  it('filters by name and says when nothing matches (FR3.13)', async () => {
    vi.mocked(localReposApi.list).mockResolvedValue([inventory, billing])
    renderTab()
    const user = userEvent.setup()
    await screen.findByText('Not linked')
    await user.type(screen.getByLabelText('Search local repositories'), 'billing')
    expect(screen.queryByRole('button', { name: /inventory-api/ })).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: /legacy-billing/ })).toBeInTheDocument()
    await user.type(screen.getByLabelText('Search local repositories'), 'zzz')
    expect(screen.getByText('No repositories found')).toBeInTheDocument()
  })

  it('shows the empty state when nothing was uploaded', async () => {
    vi.mocked(localReposApi.list).mockResolvedValue([])
    renderTab()
    expect(await screen.findByText('No local repositories yet.')).toBeInTheDocument()
  })

  // ATC-49
  it('shows upload progress, then success, for a new repository (FR3.18)', async () => {
    vi.mocked(localReposApi.list).mockResolvedValue([inventory])
    const upload = controlled<LocalRepo>()
    vi.mocked(localReposApi.upload).mockImplementation((_name, _file, progress) => {
      upload.call.progress = progress!
      return upload.promise
    })
    renderTab()
    const user = userEvent.setup()
    await screen.findByRole('button', { name: /inventory-api/ })
    await user.upload(screen.getByTestId('zip-input'), zip())
    await user.click(screen.getByRole('button', { name: 'Upload' }))
    expect(localReposApi.upload).toHaveBeenCalledWith('legacy-billing', expect.any(File), expect.any(Function))

    act(() => upload.call.progress(0.25))
    expect(screen.getByRole('progressbar')).toHaveAttribute('aria-valuenow', '25')
    act(() => upload.call.progress(0.75))
    expect(screen.getByRole('progressbar')).toHaveAttribute('aria-valuenow', '75')

    await act(async () => upload.resolve(billing))
    expect(await screen.findByText('Repository uploaded.')).toBeInTheDocument()
    expect(screen.queryByRole('progressbar')).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: /legacy-billing/ })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /inventory-api/ })).toBeInTheDocument()
  })

  // ATC-50
  it('shows the rejection reason when the archive is refused (FR3.18)', async () => {
    vi.mocked(localReposApi.list).mockResolvedValue([inventory])
    const upload = controlled<LocalRepo>()
    vi.mocked(localReposApi.upload).mockImplementation((_name, _file, progress) => {
      upload.call.progress = progress!
      return upload.promise
    })
    renderTab()
    const user = userEvent.setup()
    await screen.findByRole('button', { name: /inventory-api/ })
    await user.upload(screen.getByTestId('zip-input'), zip())
    await user.click(screen.getByRole('button', { name: 'Upload' }))
    act(() => upload.call.progress(0.5))
    expect(screen.getByRole('progressbar')).toHaveAttribute('aria-valuenow', '50')

    await act(async () => upload.reject(rejected()))
    expect(await screen.findByRole('alert')).toHaveTextContent(NO_PYTHON)
    expect(screen.queryByRole('progressbar')).not.toBeInTheDocument()
    expect(screen.queryByText('Repository uploaded.')).not.toBeInTheDocument()
    // The list still shows the previous state.
    expect(screen.getAllByRole('button', { name: /inventory-api|legacy-billing/ })).toHaveLength(1)
    expect(within(versionInput('inventory-api').row).getByText('v2')).toBeInTheDocument()
  })

  it('shows progress and the result for a new version (FR3.18)', async () => {
    vi.mocked(localReposApi.list).mockResolvedValue([billing])
    const upload = controlled<LocalRepo>()
    vi.mocked(localReposApi.uploadVersion).mockImplementation((_id, _file, progress) => {
      upload.call.progress = progress!
      return upload.promise
    })
    renderTab()
    const user = userEvent.setup()
    await screen.findByRole('button', { name: /legacy-billing/ })
    await user.upload(versionInput('legacy-billing').input, zip('v2.zip'))
    expect(localReposApi.uploadVersion).toHaveBeenCalledWith(2, expect.any(File), expect.any(Function))

    act(() => upload.call.progress(0.5))
    expect(screen.getByRole('button', { name: 'Uploading 50%' })).toBeDisabled()

    const v2 = { ...billing, latest_version: 2, current: version(2, []), versions: [version(2, []), version(1, [])] }
    await act(async () => upload.resolve(v2))
    const { row } = versionInput('legacy-billing')
    expect(within(row).getByText('v2')).toBeInTheDocument()
    expect(within(row).getByRole('button', { name: 'Upload New Version' })).toBeEnabled()
  })

  it('shows the reason for a rejected version and keeps the current one (FR3.18)', async () => {
    vi.mocked(localReposApi.list).mockResolvedValue([billing])
    const upload = controlled<LocalRepo>()
    vi.mocked(localReposApi.uploadVersion).mockImplementation((_id, _file, progress) => {
      upload.call.progress = progress!
      return upload.promise
    })
    renderTab()
    const user = userEvent.setup()
    await screen.findByRole('button', { name: /legacy-billing/ })
    await user.upload(versionInput('legacy-billing').input, zip('v2.zip'))
    act(() => upload.call.progress(0.5))
    expect(screen.getByRole('button', { name: 'Uploading 50%' })).toBeInTheDocument()

    await act(async () => upload.reject(rejected()))
    const { row } = versionInput('legacy-billing')
    expect(within(row).getByText(NO_PYTHON)).toBeInTheDocument()
    expect(within(row).getByText('v1')).toBeInTheDocument()
    expect(within(row).getByRole('button', { name: 'Upload New Version' })).toBeEnabled()
  })

  it('formats Used by', () => {
    expect(usedBy([])).toBe('No scans')
    expect(usedBy([7])).toBe('Scan #7')
    expect(usedBy([5, 6])).toBe('Scans #5–#6')
    expect(usedBy([1, 3])).toBe('Scans #1, #3')
  })
})
