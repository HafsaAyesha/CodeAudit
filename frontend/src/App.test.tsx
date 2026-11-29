import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { AxiosError, AxiosHeaders } from 'axios'
import { MemoryRouter } from 'react-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import App from './App'
import { authApi, meApi, type User } from './api/auth'
import { SESSION_EXPIRED_EVENT } from './api/client'
import { AuthProvider } from './auth/AuthProvider'
import { ThemeProvider } from './theme/ThemeContext'

vi.mock('./api/auth', () => ({
  authApi: {
    login: vi.fn(),
    register: vi.fn(),
    logout: vi.fn(),
    forgotPassword: vi.fn(),
    checkResetToken: vi.fn(),
    resetPassword: vi.fn(),
  },
  meApi: { get: vi.fn() },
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

  it('shows the generic error for wrong credentials (E2.3)', async () => {
    vi.mocked(meApi.get).mockRejectedValue(apiError(401, { code: 'not_authenticated', message: '' }))
    vi.mocked(authApi.login).mockRejectedValue(
      apiError(401, { code: 'invalid_credentials', message: 'Invalid email or password.' }),
    )
    renderAt('/login')
    const user = userEvent.setup()
    await user.type(await screen.findByLabelText('Email'), 'sara@example.com')
    await user.type(screen.getByLabelText('Password'), 'Wrong1234')
    await user.click(screen.getByRole('button', { name: 'Log In' }))
    expect(await screen.findByText('Invalid email or password.')).toBeInTheDocument()
  })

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

  it('checks that passwords match before registering (E1.4)', async () => {
    vi.mocked(meApi.get).mockRejectedValue(apiError(401, { code: 'not_authenticated', message: '' }))
    renderAt('/register')
    const user = userEvent.setup()
    await user.type(await screen.findByLabelText('Full Name'), 'Sara Ahmed')
    await user.type(screen.getByLabelText('Email'), 'sara@example.com')
    await user.type(screen.getByLabelText('Password'), 'Secret123')
    await user.type(screen.getByLabelText('Confirm Password'), 'Other1234')
    await user.click(screen.getByRole('button', { name: 'Create Account' }))
    expect(await screen.findByText('Passwords do not match.')).toBeInTheDocument()
    expect(authApi.register).not.toHaveBeenCalled()
  })

  it('shows an expired reset link (E2.11)', async () => {
    vi.mocked(meApi.get).mockRejectedValue(apiError(401, { code: 'not_authenticated', message: '' }))
    vi.mocked(authApi.checkResetToken).mockRejectedValue(apiError(410, { code: 'reset_link_expired', message: '' }))
    renderAt('/reset-password?token=abc')
    expect(await screen.findByText('This reset link has expired.')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Request a new reset link' })).toBeInTheDocument()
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
  })

  it('shows the profile tab for a signed-in user', async () => {
    vi.mocked(meApi.get).mockResolvedValue(sara)
    renderAt('/settings')
    await waitFor(() => expect(screen.getByRole('heading', { name: 'Profile' })).toBeInTheDocument())
    expect(screen.getByDisplayValue('sara@example.com')).toBeInTheDocument()
  })
})
