// Module 1 functional tests: profile, password change, settings and account deletion.
// Split from src/app/routes/AppRoutes.test.tsx; test names are unchanged.
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { AxiosError, AxiosHeaders } from 'axios'
import { MemoryRouter } from 'react-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import App from '../../../src/app/routes/AppRoutes'
import type { User } from '../../../src/business/entities/auth'
import { authApi, meApi } from '../../../src/persistence/api/endpoints/auth'
import { AuthProvider } from '../../../src/business/state/AuthProvider'
import { ThemeProvider } from '../../../src/app/providers/ThemeProvider'

vi.mock('../../../src/persistence/api/endpoints/auth', () => ({
  authApi: {
    login: vi.fn(),
    register: vi.fn(),
    logout: vi.fn(),
    verifyEmail: vi.fn(),
    resendVerification: vi.fn(),
    forgotPassword: vi.fn(),
    checkResetToken: vi.fn(),
    resetPassword: vi.fn(),
  },
  meApi: {
    get: vi.fn(),
    updateProfile: vi.fn(),
    changePassword: vi.fn(),
    updateSettings: vi.fn(),
    runningJobs: vi.fn(),
    deleteAccount: vi.fn(),
  },
}))

const sara: User = {
  id: 1,
  full_name: 'Sara Ahmed',
  email: 'sara@example.com',
  theme: 'LIGHT',
  default_findings_filters: null,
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

function renderAt(path: string) {
  return render(
    <ThemeProvider>
      <MemoryRouter initialEntries={[path]}>
        <AuthProvider>
          <App />
        </AuthProvider>
      </MemoryRouter>
    </ThemeProvider>,
  )
}

beforeEach(() => {
  vi.resetAllMocks()
})

// The app sidebar and the Profile and Settings page heading (layout around Module 1's pages).
describe('sidebar', () => {
  it('collapses to icons and remembers it', async () => {
    vi.mocked(meApi.get).mockResolvedValue(sara)
    localStorage.removeItem('codeaudit.sidebar-collapsed')
    renderAt('/settings/profile')
    const user = userEvent.setup()
    await user.click(await screen.findByRole('button', { name: 'Collapse sidebar' }))
    expect(screen.getByRole('button', { name: 'Expand sidebar' })).toHaveAttribute('aria-expanded', 'false')
    expect(screen.getByRole('link', { name: 'Projects' })).toHaveAttribute('title', 'Projects')
    expect(localStorage.getItem('codeaudit.sidebar-collapsed')).toBe('1')
    await user.click(screen.getByRole('button', { name: 'Expand sidebar' }))
    expect(localStorage.getItem('codeaudit.sidebar-collapsed')).toBe('0')
  })

  it('shows one page heading and the current tab in the breadcrumb', async () => {
    vi.mocked(meApi.get).mockResolvedValue(sara)
    renderAt('/settings/profile')
    expect(await screen.findAllByRole('heading', { name: 'Profile and Settings' })).toHaveLength(1)
    expect(screen.queryByText(/continue after you log out/)).not.toBeInTheDocument()
  })
})

describe('profile and account, Phase 4', () => {
  it('changes the password and clears the form (FR3.3)', async () => {
    vi.mocked(meApi.get).mockResolvedValue(sara)
    vi.mocked(meApi.changePassword).mockResolvedValue({} as never)
    renderAt('/settings')
    const user = userEvent.setup()
    await user.type(await screen.findByLabelText('Current Password'), 'oldpass123')
    await user.type(screen.getByLabelText('New Password'), 'newpass456')
    await user.type(screen.getByLabelText('Confirm New Password'), 'newpass456')
    await user.click(screen.getByRole('button', { name: 'Change Password' }))
    expect(await screen.findByText('Password changed.')).toBeInTheDocument()
    expect(meApi.changePassword).toHaveBeenCalledWith({
      current_password: 'oldpass123',
      new_password: 'newpass456',
      confirm_password: 'newpass456',
    })
    expect(screen.getByLabelText('Current Password')).toHaveValue('')
  })

  it('shows the wrong current password error (E3.4)', async () => {
    vi.mocked(meApi.get).mockResolvedValue(sara)
    vi.mocked(meApi.changePassword).mockRejectedValue(
      apiError(400, { code: 'wrong_password', message: 'Current password is incorrect.' }),
    )
    renderAt('/settings')
    const user = userEvent.setup()
    await user.type(await screen.findByLabelText('Current Password'), 'wrongpass1')
    await user.type(screen.getByLabelText('New Password'), 'newpass456')
    await user.type(screen.getByLabelText('Confirm New Password'), 'newpass456')
    await user.click(screen.getByRole('button', { name: 'Change Password' }))
    expect(await screen.findByText('Current password is incorrect.')).toBeInTheDocument()
  })

  it('deletes the account after password and DELETE confirmation (FR3.6)', async () => {
    vi.mocked(meApi.get).mockResolvedValue(sara)
    vi.mocked(meApi.runningJobs).mockResolvedValue({ running: false })
    vi.mocked(meApi.deleteAccount).mockResolvedValue({} as never)
    renderAt('/settings')
    const user = userEvent.setup()
    await user.click(await screen.findByRole('button', { name: 'Delete Account' }))
    const confirm = await screen.findByRole('button', { name: 'Permanently Delete Account' })
    await user.type(screen.getByLabelText('Password'), 'oldpass123')
    expect(confirm).toBeDisabled()
    await user.type(screen.getByLabelText('Type "DELETE" to confirm'), 'DELETE')
    await user.click(confirm)
    expect(await screen.findByText('Your account has been deleted.')).toBeInTheDocument()
    expect(meApi.deleteAccount).toHaveBeenCalledWith('oldpass123')
  })
})

describe('Module 1 acceptance, Phase 10', () => {
  it('saves the profile and says so (E3.2)', async () => {
    vi.mocked(meApi.get).mockResolvedValue(sara)
    vi.mocked(meApi.updateProfile).mockResolvedValue({ ...sara, full_name: 'Sara A.' })
    renderAt('/settings')
    const user = userEvent.setup()
    const name = await screen.findByLabelText('Full Name')
    await user.clear(name)
    await user.type(name, 'Sara A.')
    await user.click(screen.getByRole('button', { name: 'Save Changes' }))
    expect(await screen.findByText('Profile updated.')).toBeInTheDocument()
    expect(meApi.updateProfile).toHaveBeenCalledWith(expect.objectContaining({ full_name: 'Sara A.' }))
  })

  it('saves and applies the theme and default filters (E3.6)', async () => {
    vi.mocked(meApi.get).mockResolvedValue(sara)
    vi.mocked(meApi.updateSettings).mockImplementation(async (body) => ({ ...sara, ...body }))
    renderAt('/settings')
    const user = userEvent.setup()
    const dark = await screen.findByRole('radio', { name: 'Dark' })
    await user.click(dark)
    expect(dark).toHaveAttribute('aria-checked', 'true')
    const high = screen.getByRole('button', { name: 'High' })
    await user.click(high)
    expect(high).toHaveAttribute('aria-pressed', 'true')
    await user.click(screen.getByRole('button', { name: 'Save Settings' }))
    expect(await screen.findByText('Settings saved.')).toBeInTheDocument()
    expect(meApi.updateSettings).toHaveBeenCalledWith({ theme: 'DARK', default_findings_filters: { severity: ['HIGH'], status: [] } })
    expect(document.documentElement.dataset.theme).toBe('dark')
  })

  it('shows a picked theme at once and goes back to the saved one when left unsaved', async () => {
    vi.mocked(meApi.get).mockResolvedValue(sara)
    renderAt('/settings')
    const user = userEvent.setup()
    await user.click(await screen.findByRole('radio', { name: 'Dark' }))
    expect(document.documentElement.dataset.theme).toBe('dark')
    expect(meApi.updateSettings).not.toHaveBeenCalled()
    await user.click(screen.getByRole('link', { name: /Projects/ }))
    await waitFor(() => expect(document.documentElement.dataset.theme).toBe('light'))
  })

  it('offers only Light and Dark themes, and no log-out note (UI-1)', async () => {
    vi.mocked(meApi.get).mockResolvedValue(sara)
    renderAt('/settings')
    expect(await screen.findByRole('radio', { name: 'Light' })).toBeInTheDocument()
    expect(screen.getAllByRole('radio').map((r) => r.textContent)).toEqual(['Light', 'Dark'])
    expect(screen.queryByText(/continue after you log out/)).not.toBeInTheDocument()
  })

  it('moves keyboard focus into and out of a confirmation (accessibility)', async () => {
    vi.mocked(meApi.get).mockResolvedValue(sara)
    renderAt('/settings')
    const user = userEvent.setup()
    const logOut = (await screen.findAllByRole('button', { name: 'Log Out' }))[0]
    logOut.focus()
    await user.keyboard('{Enter}')
    expect(screen.getByRole('button', { name: 'Cancel' })).toHaveFocus()
    await user.keyboard('{Escape}')
    expect(screen.queryByRole('button', { name: 'Cancel' })).not.toBeInTheDocument()
    expect(screen.getAllByRole('button', { name: 'Log Out' })[0]).toHaveFocus()
    expect(authApi.logout).not.toHaveBeenCalled()
  })

  it('moves between theme options with the arrow keys (accessibility)', async () => {
    vi.mocked(meApi.get).mockResolvedValue(sara)
    renderAt('/settings')
    const user = userEvent.setup()
    const light = await screen.findByRole('radio', { name: 'Light' })
    light.focus()
    await user.keyboard('{ArrowRight}')
    const dark = screen.getByRole('radio', { name: 'Dark' })
    expect(dark).toHaveFocus()
    expect(dark).toHaveAttribute('aria-checked', 'true')
    expect(light).toHaveAttribute('tabindex', '-1')
  })
})

// M4 is outside the M1, M5, M6 and M8 release, so Profile and Settings hides AI Providers.
describe('AI Providers hidden', () => {
  it('has no AI Providers tab and redirects its old address to Profile', async () => {
    vi.mocked(meApi.get).mockResolvedValue(sara)
    renderAt('/settings/ai-providers')
    expect(await screen.findByRole('tab', { name: 'Profile' })).toBeInTheDocument()
    await waitFor(() => expect(screen.getByRole('tab', { name: 'Profile' })).toHaveClass('active'))
    expect(screen.getAllByRole('tab').map((t) => t.textContent)).toEqual(['Profile', 'GitHub', 'Local Repositories'])
    expect(screen.queryByText(/API keys for AI fixes/)).not.toBeInTheDocument()
    expect(screen.getByText('Manage your account and connected repositories.')).toBeInTheDocument()
  })
})
