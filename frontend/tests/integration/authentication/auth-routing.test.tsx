// Module 1 integration: the whole app (routes, AuthProvider, RequireAuth and the pages) with only
// the auth API mocked. Protected routes, session end and navigation between the auth pages.
// Split from src/app/routes/AppRoutes.test.tsx; test names are unchanged.
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { AxiosError, AxiosHeaders } from 'axios'
import { MemoryRouter } from 'react-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import App from '../../../src/app/routes/AppRoutes'
import type { User } from '../../../src/business/entities/auth'
import { authApi, meApi } from '../../../src/persistence/api/endpoints/auth'
import { SESSION_EXPIRED_EVENT } from '../../../src/persistence/api/clients/http'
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

describe('authentication', () => {
  it('sends logged-out users to Log In (E2.6)', async () => {
    vi.mocked(meApi.get).mockRejectedValue(apiError(401, { code: 'not_authenticated', message: '' }))
    renderAt('/projects')
    expect(await screen.findByRole('heading', { name: 'Log in to CodeAudit' })).toBeInTheDocument()
  })

  // ATC-104
  it('logs in and opens Projects (E2.5)', async () => {
    vi.mocked(meApi.get).mockRejectedValue(apiError(401, { code: 'not_authenticated', message: '' }))
    vi.mocked(authApi.login).mockResolvedValue(sara)
    renderAt('/login')
    const user = userEvent.setup()
    await user.type(await screen.findByLabelText('Email'), 'sara@example.com')
    await user.type(screen.getByLabelText('Password'), 'Secret123')
    await user.click(screen.getByRole('button', { name: 'Log In' }))
    expect(await screen.findByRole('heading', { name: 'Projects' })).toBeInTheDocument()
    expect(screen.getByText('Sara Ahmed')).toBeInTheDocument()
  })

  it('keeps a signed-out visitor on the reset link instead of sending them to Log In', async () => {
    // As the real client does: the start-up /me call gets a 401 and announces it.
    vi.mocked(meApi.get).mockImplementation(async () => {
      await new Promise((r) => setTimeout(r, 0)) // the response arrives after mounting
      window.dispatchEvent(new CustomEvent(SESSION_EXPIRED_EVENT, { detail: { expired: false } }))
      throw apiError(401, { code: 'not_authenticated', message: '' })
    })
    vi.mocked(authApi.checkResetToken).mockResolvedValue({} as never)
    vi.mocked(authApi.resetPassword).mockResolvedValue({ message: 'Password reset. Please log in.' })
    renderAt('/reset-password?token=abc')
    expect(await screen.findByLabelText('New Password')).toBeInTheDocument()
    await userEvent.type(screen.getByLabelText('New Password'), 'new-pass-123')
    await userEvent.type(screen.getByLabelText('Confirm New Password'), 'new-pass-123')
    await userEvent.click(screen.getByRole('button', { name: 'Set New Password' }))
    expect(authApi.resetPassword).toHaveBeenCalledWith({
      token: 'abc', password: 'new-pass-123', confirm_password: 'new-pass-123',
    })
    expect(await screen.findByText('Password reset. Please log in.')).toBeInTheDocument()
  })

  it('sends a signed-in user to Log In when the session ends (E2.7)', async () => {
    vi.mocked(meApi.get).mockResolvedValue(sara)
    renderAt('/settings')
    await screen.findByRole('heading', { name: 'Profile' })
    window.dispatchEvent(new CustomEvent(SESSION_EXPIRED_EVENT, { detail: { expired: true } }))
    expect(await screen.findByRole('heading', { name: 'Log in to CodeAudit' })).toBeInTheDocument()
    expect(screen.getByText('Your session has expired.')).toBeInTheDocument()
  })

  it('shows the profile tab for a signed-in user', async () => {
    vi.mocked(meApi.get).mockResolvedValue(sara)
    renderAt('/settings')
    await waitFor(() => expect(screen.getByRole('heading', { name: 'Profile' })).toBeInTheDocument())
    expect(screen.getByDisplayValue('sara@example.com')).toBeInTheDocument()
  })
})

describe('Module 1 acceptance, Phase 10', () => {
  it('links Register, Log In and password recovery to each other (E1.6, FR2.5, E2.8, FR2.10)', async () => {
    vi.mocked(meApi.get).mockRejectedValue(apiError(401, { code: 'unauthenticated', message: '' }))
    renderAt('/register')
    const user = userEvent.setup()
    await user.click(await screen.findByRole('link', { name: 'Log in' }))
    expect(await screen.findByRole('heading', { name: 'Log in to CodeAudit' })).toBeInTheDocument()
    await user.click(screen.getByRole('link', { name: 'Forgot password?' }))
    expect(await screen.findByRole('heading', { name: 'Reset your password' })).toBeInTheDocument()
    await user.click(screen.getByRole('link', { name: /Back to Log In/ }))
    await user.click(await screen.findByRole('link', { name: 'Create an account' }))
    expect(await screen.findByRole('heading', { name: 'Create your CodeAudit account' })).toBeInTheDocument()
  })
})
