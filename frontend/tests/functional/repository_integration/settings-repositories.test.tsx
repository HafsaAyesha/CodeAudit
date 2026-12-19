// Module 6 functional tests: the GitHub and Local Repositories tabs (Phase 2 checks, E3.x).
// Moved from src/presentation/pages/settings/repositories.test.tsx.
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import type { GitHubConnection, LocalRepo } from '../../../src/business/entities/repositories'
import { githubApi, localReposApi } from '../../../src/persistence/api/endpoints/repositories'
import GitHubTab from '../../../src/presentation/pages/settings/GitHubTab'
import LocalReposTab from '../../../src/presentation/pages/settings/LocalReposTab'

vi.mock('../../../src/persistence/api/endpoints/repositories', () => ({
  githubApi: { connection: vi.fn(), connect: vi.fn(), repositories: vi.fn(), branches: vi.fn(), revoke: vi.fn() },
  localReposApi: { list: vi.fn(), upload: vi.fn(), uploadVersion: vi.fn(), remove: vi.fn() },
}))

const permissions = [
  { name: 'Metadata', access: 'read', reason: null },
  { name: 'Contents', access: 'read and write', reason: 'to create fix branches' },
  { name: 'Pull requests', access: 'read and write', reason: 'to post comments and open fix Pull Requests' },
]
const notConnected: GitHubConnection = {
  configured: true,
  connected: false,
  status: null,
  account_login: null,
  account_type: null,
  repository_count: null,
  connected_at: null,
  last_refreshed_at: null,
  manage_url: null,
  permissions,
}
const connected: GitHubConnection = {
  ...notConnected,
  connected: true,
  status: 'CONNECTED',
  account_login: 'acme-labs',
  account_type: 'ORGANIZATION',
  repository_count: 2,
  connected_at: '2026-10-20T10:00:00Z',
  manage_url: 'https://github.com/organizations/acme-labs/settings/installations/42',
}

const repo: LocalRepo = {
  id: 1,
  name: 'legacy-billing',
  latest_version: 2,
  created_at: '2026-10-01T10:00:00Z',
  linked_project: null,
  current: { version_number: 2, archive_size_bytes: 2_000_000, extracted_size_bytes: 5_000_000, python_file_count: 40, uploaded_at: '2026-10-18T10:00:00Z', scan_numbers: [] },
  versions: [
    { version_number: 2, archive_size_bytes: 2_000_000, extracted_size_bytes: 5_000_000, python_file_count: 40, uploaded_at: '2026-10-18T10:00:00Z', scan_numbers: [] },
    { version_number: 1, archive_size_bytes: 1_000_000, extracted_size_bytes: 3_000_000, python_file_count: 30, uploaded_at: '2026-10-01T10:00:00Z', scan_numbers: [] },
  ],
}

const renderTab = (el: React.ReactElement) => render(<MemoryRouter>{el}</MemoryRouter>)

beforeEach(() => vi.resetAllMocks())

describe('GitHub tab', () => {
  it('shows permissions and the Authorize button when not connected (E3.11)', async () => {
    vi.mocked(githubApi.connection).mockResolvedValue(notConnected)
    renderTab(<GitHubTab />)
    expect(await screen.findByRole('button', { name: 'Authorize GitHub App' })).toBeEnabled()
    expect(screen.getByText(/to create fix branches/)).toBeInTheDocument()
  })

  it('lists repositories and filters them (E3.17)', async () => {
    vi.mocked(githubApi.connection).mockResolvedValue(connected)
    vi.mocked(githubApi.repositories).mockResolvedValue({
      last_refreshed_at: new Date().toISOString(),
      repositories: [
        { id: 1, full_name: 'acme-labs/payments-service', name: 'payments-service', private: true, default_branch: 'main', updated_at: null, project: null },
        { id: 2, full_name: 'acme-labs/shared-utils', name: 'shared-utils', private: false, default_branch: 'main', updated_at: null, project: null },
      ],
    })
    renderTab(<GitHubTab />)
    expect(await screen.findByText('payments-service')).toBeInTheDocument()
    const user = userEvent.setup()
    await user.type(screen.getByLabelText('Search repositories'), 'shared')
    expect(screen.queryByText('payments-service')).not.toBeInTheDocument()
    await user.clear(screen.getByLabelText('Search repositories'))
    await user.type(screen.getByLabelText('Search repositories'), 'zzz')
    expect(screen.getByText('No repositories found')).toBeInTheDocument()
  })
})

describe('Local Repositories tab', () => {
  it('rejects a non-zip file before uploading (E3.19)', async () => {
    vi.mocked(localReposApi.list).mockResolvedValue([])
    renderTab(<LocalReposTab />)
    const user = userEvent.setup({ applyAccept: false })
    await user.upload(await screen.findByTestId('zip-input'), new File(['x'], 'repo.tar', { type: 'application/x-tar' }))
    expect(screen.getByText('Only .zip files are accepted.')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Upload' })).toBeDisabled()
  })

  it('uploads a zip and shows it in the list (E3.22)', async () => {
    vi.mocked(localReposApi.list).mockResolvedValue([])
    vi.mocked(localReposApi.upload).mockResolvedValue({ ...repo, latest_version: 1, versions: [repo.versions[1]], current: repo.versions[1] })
    renderTab(<LocalReposTab />)
    const user = userEvent.setup()
    await user.upload(await screen.findByTestId('zip-input'), new File(['PK'], 'legacy-billing.zip', { type: 'application/zip' }))
    expect(screen.getByLabelText('Repository name')).toHaveValue('legacy-billing')
    await user.click(screen.getByRole('button', { name: 'Upload' }))
    expect(await screen.findByText('Repository uploaded.')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /legacy-billing/ })).toBeInTheDocument()
  })

  it('shows version history when a row is expanded (E3.24)', async () => {
    vi.mocked(localReposApi.list).mockResolvedValue([repo])
    renderTab(<LocalReposTab />)
    const user = userEvent.setup()
    await user.click(await screen.findByRole('button', { name: /legacy-billing/ }))
    expect(screen.getByText('Version history')).toBeInTheDocument()
    expect(screen.getByText('Current')).toBeInTheDocument()
  })
})
