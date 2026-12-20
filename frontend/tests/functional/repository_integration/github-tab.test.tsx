// Module 6 functional tests: the GitHub tab (MK3.2). Moved from src/presentation/pages/settings/GitHubTab.test.tsx.
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { AxiosError, AxiosHeaders } from 'axios'
import { MemoryRouter } from 'react-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import type { GitHubConnection, GitHubRepo } from '../../../src/business/entities/repositories'
import { githubApi } from '../../../src/persistence/api/endpoints/repositories'
import GitHubTab from '../../../src/presentation/pages/settings/GitHubTab'

vi.mock('../../../src/persistence/api/endpoints/repositories', () => ({
  githubApi: { connection: vi.fn(), connect: vi.fn(), repositories: vi.fn(), revoke: vi.fn() },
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
  connected_at: '2026-11-01T10:00:00Z',
  last_refreshed_at: '2026-11-01T10:00:00Z',
  manage_url: 'https://github.com/organizations/acme-labs/settings/installations/42',
}
const repo = (id: number, full_name: string): GitHubRepo => ({
  id,
  full_name,
  name: full_name.split('/')[1],
  private: true,
  default_branch: 'main',
  updated_at: null,
  project: null,
})
const two = [repo(11, 'acme-labs/payments-service'), repo(12, 'acme-labs/shared-utils')]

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

function renderAt(path = '/settings/github') {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <GitHubTab />
    </MemoryRouter>,
  )
}

beforeEach(() => {
  vi.resetAllMocks()
})

describe('GitHub tab (MK3.2)', () => {
  it('shows the requested permissions and Authorize when not connected (E3.11, FR3.7)', async () => {
    vi.mocked(githubApi.connection).mockResolvedValue(notConnected)
    renderAt()
    expect(await screen.findByText('Not connected')).toBeInTheDocument()
    expect(screen.getByText('CodeAudit requests these repository permissions')).toBeInTheDocument()
    expect(screen.getByText('Pull requests')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Authorize GitHub App' })).toBeEnabled()
    expect(githubApi.repositories).not.toHaveBeenCalled()
  })

  it('shows the cancel message after GitHub sends the user back (E3.12)', async () => {
    vi.mocked(githubApi.connection).mockResolvedValue(notConnected)
    renderAt('/settings/github?error=GitHub+authorization+was+not+completed.')
    expect(await screen.findByText('GitHub authorization was not completed.')).toBeInTheDocument()
  })

  it('shows the account, repository count, manage link and repositories when connected (FR3.9, FR3.10, FR3.12)', async () => {
    vi.mocked(githubApi.connection).mockResolvedValue(connected)
    vi.mocked(githubApi.repositories).mockResolvedValue({ repositories: two, last_refreshed_at: '2026-11-01T10:00:00Z' })
    renderAt('/settings/github?connected=1')
    expect(await screen.findByText('GitHub connected.')).toBeInTheDocument()
    expect(screen.getByText('acme-labs')).toBeInTheDocument()
    expect(screen.getByText(/2 repositories accessible/)).toBeInTheDocument()
    const manage = screen.getByRole('link', { name: 'Manage repository access on GitHub' })
    expect(manage).toHaveAttribute('href', connected.manage_url)
    expect(manage).toHaveAttribute('target', '_blank')
    expect(await screen.findByText('payments-service')).toBeInTheDocument()
    expect(screen.getAllByRole('link', { name: 'Create Project' })[0]).toHaveAttribute(
      'href',
      '/projects/new?source=github&repo=acme-labs%2Fpayments-service',
    )
  })

  it('updates the list and the count on Refresh, and keeps the list when Refresh fails (E3.15)', async () => {
    vi.mocked(githubApi.connection).mockResolvedValue(connected)
    vi.mocked(githubApi.repositories)
      .mockResolvedValueOnce({ repositories: two, last_refreshed_at: '2026-11-01T10:00:00Z' })
      .mockResolvedValueOnce({ repositories: [two[0]], last_refreshed_at: '2026-11-02T10:00:00Z' })
      .mockRejectedValueOnce(apiError(502, { code: 'github_error', message: 'GitHub could not list repositories (HTTP 500).' }))
    renderAt()
    const user = userEvent.setup()
    await screen.findByText('shared-utils')
    await user.click(screen.getByRole('button', { name: 'Refresh' }))
    await waitFor(() => expect(screen.queryByText('shared-utils')).not.toBeInTheDocument())
    expect(screen.getByText(/1 repositories accessible/)).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Refresh' }))
    expect(await screen.findByText('GitHub could not list repositories (HTTP 500).')).toBeInTheDocument()
    expect(screen.getByText('payments-service')).toBeInTheDocument()
  })

  it('filters repositories and says when nothing matches (E3.17)', async () => {
    vi.mocked(githubApi.connection).mockResolvedValue(connected)
    vi.mocked(githubApi.repositories).mockResolvedValue({ repositories: two, last_refreshed_at: '2026-11-01T10:00:00Z' })
    renderAt()
    const user = userEvent.setup()
    await screen.findByText('shared-utils')
    await user.type(screen.getByLabelText('Search repositories'), 'payments')
    expect(screen.queryByText('shared-utils')).not.toBeInTheDocument()
    await user.clear(screen.getByLabelText('Search repositories'))
    await user.type(screen.getByLabelText('Search repositories'), 'zzz')
    expect(screen.getByText('No repositories found')).toBeInTheDocument()
  })

  // ATC-51
  it('revokes only after confirmation and shows the not-connected state (E3.14)', async () => {
    vi.mocked(githubApi.connection).mockResolvedValueOnce(connected).mockResolvedValueOnce(notConnected)
    vi.mocked(githubApi.repositories).mockResolvedValue({ repositories: two, last_refreshed_at: '2026-11-01T10:00:00Z' })
    vi.mocked(githubApi.revoke).mockResolvedValue({} as never)
    renderAt()
    const user = userEvent.setup()
    await user.click(await screen.findByRole('button', { name: 'Revoke Authorization' }))
    expect(githubApi.revoke).not.toHaveBeenCalled()
    await user.click(screen.getByRole('button', { name: 'Revoke' }))
    expect(await screen.findByText('GitHub authorization removed.')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Authorize GitHub App' })).toBeInTheDocument()
    expect(screen.queryByText('payments-service')).not.toBeInTheDocument()
  })

  it('asks to authorize again when GitHub rejects access (E3.16)', async () => {
    vi.mocked(githubApi.connection).mockResolvedValue({ ...connected, status: 'INVALID' })
    renderAt()
    expect(await screen.findByText('Authorization required')).toBeInTheDocument()
    expect(screen.getByText(/GitHub authorization required/)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Authorize GitHub App' })).toBeInTheDocument()
    expect(githubApi.repositories).not.toHaveBeenCalled()
  })

  it('switches to Authorize when a refresh finds the App removed (E3.16)', async () => {
    vi.mocked(githubApi.connection).mockResolvedValue(connected)
    vi.mocked(githubApi.repositories).mockRejectedValue(
      apiError(409, { code: 'github_invalid', message: 'GitHub authorization required.' }),
    )
    renderAt()
    expect(await screen.findByText('Authorization required')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Authorize GitHub App' })).toBeInTheDocument()
  })

  it('continues in this tab when the browser blocks the new tab (E3.12)', async () => {
    vi.mocked(githubApi.connection).mockResolvedValue(notConnected)
    vi.mocked(githubApi.connect).mockResolvedValue('https://github.com/apps/codeaudit/installations/new?state=s')
    const assign = vi.fn()
    vi.stubGlobal('location', { ...window.location, assign })
    vi.spyOn(window, 'open').mockReturnValue(null)
    renderAt()
    const user = userEvent.setup()
    await user.click(await screen.findByRole('button', { name: 'Authorize GitHub App' }))
    expect(assign).toHaveBeenCalledWith('https://github.com/apps/codeaudit/installations/new?state=s')
    expect(screen.getByRole('button', { name: 'Authorize GitHub App' })).toBeDisabled()
    vi.unstubAllGlobals()
  })

  it('opens GitHub in a new tab and shows the connection when that tab finishes', async () => {
    vi.mocked(githubApi.connection).mockResolvedValue(notConnected)
    vi.mocked(githubApi.connect).mockResolvedValue('https://github.com/apps/codeaudit/installations/new?state=s')
    vi.mocked(githubApi.repositories).mockResolvedValue({ repositories: two, last_refreshed_at: '2026-11-01T10:00:00Z' })
    const tab = { closed: false, opener: {}, location: { href: '' }, close: vi.fn() }
    const open = vi.spyOn(window, 'open').mockReturnValue(tab as unknown as Window)
    renderAt()
    const user = userEvent.setup()
    await user.click(await screen.findByRole('button', { name: 'Authorize GitHub App' }))
    expect(open).toHaveBeenCalledTimes(1)
    await waitFor(() => expect(tab.location.href).toBe('https://github.com/apps/codeaudit/installations/new?state=s'))
    expect(tab.opener).toBeNull()
    expect(await screen.findByText(/Finish authorizing in the new GitHub tab/)).toBeInTheDocument()

    vi.mocked(githubApi.connection).mockResolvedValue(connected)
    window.dispatchEvent(new StorageEvent('storage', { key: 'codeaudit.github-connected', newValue: '1' }))
    expect(await screen.findByText('GitHub connected.')).toBeInTheDocument()
    expect(await screen.findByText('payments-service')).toBeInTheDocument()
    open.mockRestore()
  })

  it('closes the blank tab and shows the error when the server refuses to start (E3.12)', async () => {
    vi.mocked(githubApi.connection).mockResolvedValue(notConnected)
    vi.mocked(githubApi.connect).mockRejectedValue(
      apiError(503, { code: 'github_not_configured', message: 'GitHub integration is not configured.' }),
    )
    const tab = { closed: false, opener: {}, location: { href: '' }, close: vi.fn() }
    const open = vi.spyOn(window, 'open').mockReturnValue(tab as unknown as Window)
    renderAt()
    const user = userEvent.setup()
    await user.click(await screen.findByRole('button', { name: 'Authorize GitHub App' }))
    expect(await screen.findByText('GitHub integration is not configured.')).toBeInTheDocument()
    expect(tab.close).toHaveBeenCalled()
    expect(screen.getByRole('button', { name: 'Authorize GitHub App' })).toBeEnabled()
    open.mockRestore()
  })

  it('tells the tab that opened it when GitHub finishes here', async () => {
    vi.mocked(githubApi.connection).mockResolvedValue(connected)
    vi.mocked(githubApi.repositories).mockResolvedValue({ repositories: two, last_refreshed_at: '2026-11-01T10:00:00Z' })
    localStorage.removeItem('codeaudit.github-connected')
    renderAt('/settings/github?connected=1')
    expect(await screen.findByText('GitHub connected.')).toBeInTheDocument()
    expect(localStorage.getItem('codeaudit.github-connected')).not.toBeNull()
  })

  it('shows "In project" instead of Create Project for a repository already in a project (MK3.2)', async () => {
    vi.mocked(githubApi.connection).mockResolvedValue(connected)
    vi.mocked(githubApi.repositories).mockResolvedValue({
      repositories: [{ ...two[0], project: 'payments' }, two[1]],
      last_refreshed_at: '2026-11-01T10:00:00Z',
    })
    renderAt()
    expect(await screen.findByText('In project')).toBeInTheDocument()
    expect(screen.getAllByRole('link', { name: 'Create Project' })).toHaveLength(1)
  })

  it('shows the account, the list error and Refresh after a connect whose list failed (Sequence 3.14)', async () => {
    const listFailed = 'GitHub is connected, but the repository list could not be loaded. Use Refresh to try again.'
    vi.mocked(githubApi.connection).mockResolvedValue({ ...connected, repository_count: null, last_refreshed_at: null })
    vi.mocked(githubApi.repositories).mockRejectedValue(
      apiError(502, { code: 'github_error', message: 'GitHub could not list repositories (HTTP 503).' }),
    )
    renderAt(`/settings/github?connected=1&error=${encodeURIComponent(listFailed)}`)
    // The tab tries the list again on load (FR3.14); its error replaces the callback's (E3.15).
    expect(await screen.findByText('acme-labs')).toBeInTheDocument()
    expect(screen.getByText('Connected')).toBeInTheDocument()
    expect(screen.getByText(/Repository count unknown\. Use Refresh\./)).toBeInTheDocument()
    expect(screen.queryByText(/0 repositories accessible/)).not.toBeInTheDocument()
    expect(await screen.findByText('GitHub could not list repositories (HTTP 503).')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Refresh' })).toBeInTheDocument()
    expect(screen.queryByText('Authorization required')).not.toBeInTheDocument()
  })

  it('shows the callback\'s list error until the tab has a result of its own (Sequence 3.14)', async () => {
    const listFailed = 'GitHub is connected, but the repository list could not be loaded. Use Refresh to try again.'
    vi.mocked(githubApi.connection).mockResolvedValue({ ...connected, repository_count: null, last_refreshed_at: null })
    vi.mocked(githubApi.repositories).mockReturnValue(new Promise(() => {}))
    renderAt(`/settings/github?connected=1&error=${encodeURIComponent(listFailed)}`)
    expect(await screen.findByText(listFailed)).toBeInTheDocument()
    expect(await screen.findByText(/Repository count unknown\. Use Refresh\./)).toBeInTheDocument()
  })

  it('fills the count when the list loads after a failed connect list (FR3.9)', async () => {
    vi.mocked(githubApi.connection).mockResolvedValue({ ...connected, repository_count: null, last_refreshed_at: null })
    vi.mocked(githubApi.repositories).mockResolvedValue({ repositories: two, last_refreshed_at: '2026-11-02T10:00:00Z' })
    renderAt('/settings/github?connected=1')
    expect(await screen.findByText(/2 repositories accessible/)).toBeInTheDocument()
    expect(screen.queryByText(/Repository count unknown/)).not.toBeInTheDocument()
  })
})
