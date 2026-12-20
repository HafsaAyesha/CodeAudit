import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { AxiosError, AxiosHeaders } from 'axios'
import { MemoryRouter } from 'react-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import App from './AppRoutes'
import type { User } from '../../business/entities/auth'
import { authApi, meApi } from '../../persistence/api/endpoints/auth'
import { SESSION_EXPIRED_EVENT } from '../../persistence/api/clients/http'
import { AuthProvider } from '../../business/state/AuthProvider'
import { ThemeProvider } from '../providers/ThemeProvider'

vi.mock('../../persistence/api/endpoints/auth', () => ({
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
    expect(screen.getByText('Your session has expired.')).toBeInTheDocument()
  })

  it('shows the profile tab for a signed-in user', async () => {
    vi.mocked(meApi.get).mockResolvedValue(sara)
    renderAt('/settings')
    await waitFor(() => expect(screen.getByRole('heading', { name: 'Profile' })).toBeInTheDocument())
    expect(screen.getByDisplayValue('sara@example.com')).toBeInTheDocument()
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

  it('blocks Delete Account while a job is running (E3.8)', async () => {
    vi.mocked(meApi.get).mockResolvedValue(sara)
    vi.mocked(meApi.runningJobs).mockResolvedValue({ running: true })
    renderAt('/settings')
    const user = userEvent.setup()
    await user.click(await screen.findByRole('button', { name: 'Delete Account' }))
    expect(await screen.findByText('Wait for running jobs to finish before deleting your account.')).toBeInTheDocument()
    expect(screen.queryByLabelText('Password')).not.toBeInTheDocument()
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
