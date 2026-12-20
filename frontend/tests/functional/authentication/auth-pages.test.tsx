// Module 1 functional tests: Register, Log In, Log Out and password recovery pages.
// Split from src/app/routes/AppRoutes.test.tsx; test names are unchanged.
import { render, screen, within } from '@testing-library/react'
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
  // ATC-38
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

  it('shows an expired reset link (E2.11)', async () => {
    vi.mocked(meApi.get).mockRejectedValue(apiError(401, { code: 'not_authenticated', message: '' }))
    vi.mocked(authApi.checkResetToken).mockRejectedValue(apiError(410, { code: 'reset_link_expired', message: '' }))
    renderAt('/reset-password?token=abc')
    expect(await screen.findByText('This reset link has expired.')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Request a new reset link' })).toBeInTheDocument()
  })
})

describe('authentication, Phase 3 additions', () => {
  const signedOut = () =>
    vi.mocked(meApi.get).mockRejectedValue(apiError(401, { code: 'not_authenticated', message: '' }))

  it('registers, then asks for the emailed code before Log In', async () => {
    signedOut()
    vi.mocked(authApi.register).mockResolvedValue(sara)
    vi.mocked(authApi.verifyEmail).mockResolvedValue({ message: 'Email verified. Please log in.' })
    renderAt('/register')
    const user = userEvent.setup()
    await user.type(await screen.findByLabelText('Full Name'), 'Sara Ahmed')
    await user.type(screen.getByLabelText('Email'), 'sara@example.com')
    await user.type(screen.getByLabelText('Password'), 'Secret123')
    await user.type(screen.getByLabelText('Confirm Password'), 'Secret123')
    await user.click(screen.getByRole('button', { name: 'Create Account' }))
    expect(await screen.findByRole('heading', { name: 'Verify your email' })).toBeInTheDocument()
    // One instruction, with the registered address and the expiry; no second banner (E1.5).
    expect(screen.getByText(/Enter the 6-digit code we sent to/)).toHaveTextContent(
      'Enter the 6-digit code we sent to sara@example.com. It expires in 15 minutes.',
    )
    expect(screen.queryByText(/Account created/)).not.toBeInTheDocument()
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: /Resend code in/ })).toBeDisabled()
    await user.type(screen.getByLabelText('Verification Code'), '12a3456')
    await user.click(screen.getByRole('button', { name: 'Verify Email' }))
    expect(authApi.verifyEmail).toHaveBeenCalledWith({ email: 'sara@example.com', code: '123456' })
    expect(await screen.findByRole('heading', { name: 'Log in to CodeAudit' })).toBeInTheDocument()
    expect(screen.getByText('Email verified. Please log in.')).toBeInTheDocument()
  })

  it('shows a wrong or expired code next to the field, and resends after the wait', async () => {
    signedOut()
    vi.mocked(authApi.verifyEmail)
      .mockRejectedValueOnce(
        apiError(400, { code: 'code_wrong', message: 'That code is wrong. 4 tries left.', fields: { code: 'That code is wrong. 4 tries left.' } }),
      )
      .mockRejectedValueOnce(
        apiError(410, { code: 'code_expired', message: 'This code has expired.', fields: { code: 'This code has expired.' } }),
      )
    vi.mocked(authApi.resendVerification).mockResolvedValue({ message: 'We sent a new code.' })
    renderAt('/verify-email')
    const user = userEvent.setup()
    await user.type(await screen.findByLabelText('Email'), 'sara@example.com')
    await user.type(screen.getByLabelText('Verification Code'), '111111')
    await user.click(screen.getByRole('button', { name: 'Verify Email' }))
    expect(await screen.findByText('That code is wrong. 4 tries left.')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Verify Email' }))
    expect(await screen.findByText('This code has expired.')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Resend code' }))
    expect(authApi.resendVerification).toHaveBeenCalledWith('sara@example.com')
    expect(await screen.findByText('We sent a new code.')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /Resend code in/ })).toBeDisabled()
  })

  it('sends an unverified login to the code screen', async () => {
    signedOut()
    vi.mocked(authApi.login).mockRejectedValue(
      apiError(401, { code: 'email_not_verified', message: 'Please verify your email first. Enter the code we sent you.' }),
    )
    renderAt('/login')
    const user = userEvent.setup()
    await user.type(await screen.findByLabelText('Email'), 'sara@example.com')
    await user.type(screen.getByLabelText('Password'), 'Secret123')
    await user.click(screen.getByRole('button', { name: 'Log In' }))
    expect(await screen.findByRole('heading', { name: 'Verify your email' })).toBeInTheDocument()
    expect(screen.getByText('Please verify your email first. Enter the code we sent you.')).toBeInTheDocument()
  })

  it('shows server field errors next to the fields and keeps the other values (E1.2, E1.3)', async () => {
    signedOut()
    vi.mocked(authApi.register).mockRejectedValue(
      apiError(409, {
        code: 'email_taken',
        message: 'Email already registered. Please log in.',
        fields: { email: 'Email already registered. Please log in.' },
      }),
    )
    renderAt('/register')
    const user = userEvent.setup()
    await user.type(await screen.findByLabelText('Full Name'), 'Sara Ahmed')
    await user.type(screen.getByLabelText('Email'), 'sara@example.com')
    await user.type(screen.getByLabelText('Password'), 'Secret123')
    await user.type(screen.getByLabelText('Confirm Password'), 'Secret123')
    await user.click(screen.getByRole('button', { name: 'Create Account' }))
    expect((await screen.findAllByText('Email already registered. Please log in.')).length).toBeGreaterThan(0)
    expect(screen.getByLabelText('Full Name')).toHaveValue('Sara Ahmed')
  })

  it('logs out after confirmation and returns to Log In (E3.7)', async () => {
    vi.mocked(meApi.get).mockResolvedValue(sara)
    vi.mocked(authApi.logout).mockResolvedValue(undefined as never)
    renderAt('/settings/github')
    const user = userEvent.setup()
    await user.click(await screen.findByRole('button', { name: 'Log Out' }))
    expect(authApi.logout).not.toHaveBeenCalled()
    // The question opens in a pop-up dialog with Cancel and Log Out.
    const dialog = screen.getByRole('alertdialog', { name: 'Log out of CodeAudit?' })
    expect(within(dialog).getByRole('button', { name: 'Cancel' })).toHaveFocus()
    await user.click(within(dialog).getByRole('button', { name: 'Cancel' }))
    expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Log Out' }))
    await user.click(within(screen.getByRole('alertdialog')).getByRole('button', { name: 'Log Out' }))
    expect(await screen.findByRole('heading', { name: 'Log in to CodeAudit' })).toBeInTheDocument()
    expect(authApi.logout).toHaveBeenCalledTimes(1)
  })
})

describe('Module 1 acceptance, Phase 10', () => {
  it('returns to Log In with the reset message after a new password is set (E2.12)', async () => {
    vi.mocked(meApi.get).mockRejectedValue(apiError(401, { code: 'unauthenticated', message: '' }))
    vi.mocked(authApi.checkResetToken).mockResolvedValue({ data: { valid: true } } as never)
    vi.mocked(authApi.resetPassword).mockResolvedValue({ message: 'Password reset. Please log in.' } as never)
    renderAt('/reset-password?token=abc')
    const user = userEvent.setup()
    await user.type(await screen.findByLabelText('New Password'), 'newpass456')
    await user.type(screen.getByLabelText('Confirm New Password'), 'newpass456')
    await user.click(screen.getByRole('button', { name: 'Set New Password' }))
    expect(await screen.findByText('Password reset. Please log in.')).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Log in to CodeAudit' })).toBeInTheDocument()
  })
})
