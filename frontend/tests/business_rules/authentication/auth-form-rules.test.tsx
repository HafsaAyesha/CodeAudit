// Module 1 business rules in the UI: password rules (FR1.3), matching confirmation, checks
// before calling the API, lockout notice (E2.4), no account enumeration (E2.9) and the
// account-deletion guards (E3.8, E3.10). Split from src/app/routes/AppRoutes.test.tsx;
// test names are unchanged.
import { render, screen } from '@testing-library/react'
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

describe('authentication', () => {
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

  it('marks each password rule as it is met while typing (FR1.3)', async () => {
    vi.mocked(meApi.get).mockRejectedValue(apiError(401, { code: 'not_authenticated', message: '' }))
    renderAt('/register')
    const user = userEvent.setup()
    const list = await screen.findByRole('list', { name: 'Password requirements' })
    const metCount = () => list.querySelectorAll('li.met').length
    expect(metCount()).toBe(0)
    await user.type(screen.getByLabelText('Password'), 'abc')
    expect(screen.getByText('Contains a letter').closest('li')).toHaveClass('met')
    expect(screen.getByText('Contains a number').closest('li')).not.toHaveClass('met')
    await user.type(screen.getByLabelText('Password'), '12345')
    expect(metCount()).toBe(3)
  })
})

describe('authentication, Phase 3 additions', () => {
  const signedOut = () =>
    vi.mocked(meApi.get).mockRejectedValue(apiError(401, { code: 'not_authenticated', message: '' }))

  it('checks the email format and a blank password before calling the API (E2.2)', async () => {
    signedOut()
    renderAt('/login')
    const user = userEvent.setup()
    await user.type(await screen.findByLabelText('Email'), 'sara@')
    await user.click(screen.getByRole('button', { name: 'Log In' }))
    expect(await screen.findByText('Please enter a valid email address.')).toBeInTheDocument()
    expect(screen.getByText('Please enter your password.')).toBeInTheDocument()
    expect(authApi.login).not.toHaveBeenCalled()
  })

  it('shows when the user can try again and the Forgot password link after 5 failures (E2.4)', async () => {
    signedOut()
    vi.mocked(authApi.login).mockRejectedValue(
      apiError(423, { code: 'locked', message: '', locked_until: '2026-11-29T17:30:00Z' }),
    )
    renderAt('/login')
    const user = userEvent.setup()
    await user.type(await screen.findByLabelText('Email'), 'sara@example.com')
    await user.type(screen.getByLabelText('Password'), 'Wrong1234')
    await user.click(screen.getByRole('button', { name: 'Log In' }))
    expect(await screen.findByText(/You can try again at/)).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'reset your password' })).toHaveAttribute('href', '/forgot-password')
  })

  it('shows the same recovery message for any email (E2.9)', async () => {
    signedOut()
    const message = "If an account exists for this email, we've sent a reset link. It expires in 30 minutes."
    vi.mocked(authApi.forgotPassword).mockResolvedValue({ message })
    renderAt('/forgot-password')
    const user = userEvent.setup()
    await user.type(await screen.findByLabelText('Email'), 'sara@example.com')
    await user.click(screen.getByRole('button', { name: 'Send Reset Link' }))
    expect(await screen.findByText(message)).toBeInTheDocument()
    expect(authApi.forgotPassword).toHaveBeenCalledWith('sara@example.com')
    expect(screen.getByRole('link', { name: /Back to Log In/ })).toHaveAttribute('href', '/login')
  })
})

describe('profile and account, Phase 4', () => {
  it('blocks Delete Account while a job is running (E3.8)', async () => {
    vi.mocked(meApi.get).mockResolvedValue(sara)
    vi.mocked(meApi.runningJobs).mockResolvedValue({ running: true })
    renderAt('/settings')
    const user = userEvent.setup()
    await user.click(await screen.findByRole('button', { name: 'Delete Account' }))
    expect(await screen.findByText('Wait for running jobs to finish before deleting your account.')).toBeInTheDocument()
    expect(screen.queryByLabelText('Password')).not.toBeInTheDocument()
  })
})

describe('Module 1 acceptance, Phase 10', () => {
  it('keeps the account when the deletion password is wrong (E3.10)', async () => {
    vi.mocked(meApi.get).mockResolvedValue(sara)
    vi.mocked(meApi.runningJobs).mockResolvedValue({ running: false })
    vi.mocked(meApi.deleteAccount).mockRejectedValue(
      apiError(400, { code: 'wrong_password', message: 'Password is incorrect.', fields: { password: 'Password is incorrect.' } }),
    )
    renderAt('/settings')
    const user = userEvent.setup()
    await user.click(await screen.findByRole('button', { name: 'Delete Account' }))
    await user.type(await screen.findByLabelText('Password'), 'wrongpass1')
    await user.type(screen.getByLabelText('Type "DELETE" to confirm'), 'DELETE')
    await user.click(screen.getByRole('button', { name: 'Permanently Delete Account' }))
    expect((await screen.findAllByText('Password is incorrect.')).length).toBeGreaterThan(0)
    expect(screen.getByRole('heading', { name: 'Profile and Settings' })).toBeInTheDocument()
  })
})
