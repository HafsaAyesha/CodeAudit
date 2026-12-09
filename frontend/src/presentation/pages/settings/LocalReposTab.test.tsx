import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import type { LocalRepo, RepoVersion } from '../../../business/entities/repositories'
import { localReposApi } from '../../../persistence/api/endpoints/repositories'
import { usedBy } from '../../components/format'
import LocalReposTab from './LocalReposTab'

vi.mock('../../../persistence/api/endpoints/repositories', () => ({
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

  it('formats Used by', () => {
    expect(usedBy([])).toBe('No scans')
    expect(usedBy([7])).toBe('Scan #7')
    expect(usedBy([5, 6])).toBe('Scans #5–#6')
    expect(usedBy([1, 3])).toBe('Scans #1, #3')
  })
})
