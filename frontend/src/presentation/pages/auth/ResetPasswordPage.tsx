import { useEffect, useState, type FormEvent } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router'
import { authService } from '../../../business/services/auth'
import { errorDetail } from '../../../business/services/errors'
import { Alert } from '../../components/Alert'
import { Field } from '../../components/Field'
import { PasswordChecklist } from '../../components/PasswordChecklist'
import { useSubmit } from '../../../business/hooks/useForm'
import { AuthLayout } from '../../layouts/AuthLayout'

/** MK2.3: reached from the emailed link, /reset-password?token=… */
export default function ResetPasswordPage() {
  const [params] = useSearchParams()
  const token = params.get('token') ?? ''
  const navigate = useNavigate()
  const [status, setStatus] = useState<'checking' | 'valid' | 'expired'>(token ? 'checking' : 'expired')
  const [form, setForm] = useState({ password: '', confirm_password: '' })
  const { busy, error, fields, run, setFields } = useSubmit()

  useEffect(() => {
    if (!token) return
    authService
      .checkResetToken(token)
      .then(() => setStatus('valid'))
      .catch(() => setStatus('expired'))
  }, [token])

  async function onSubmit(e: FormEvent) {
    e.preventDefault()
    if (form.password !== form.confirm_password) {
      setFields({ confirm_password: 'Passwords do not match.' })
      return
    }
    let expired = false
    const res = await run(() =>
      authService.resetPassword({ token, ...form }).catch((err) => {
        expired = errorDetail(err).code === 'reset_link_expired'
        throw err
      }),
    )
    if (res) navigate('/login', { replace: true, state: { notice: res.message } })
    else if (expired) setStatus('expired')
  }

  return (
    <AuthLayout>
      <h1 className="auth-title">Set a new password</h1>
      <p className="auth-sub">Choose a new password for your CodeAudit account.</p>
      {status === 'checking' && <p className="muted">Checking your link…</p>}
      {status === 'expired' && (
        <>
          <Alert kind="error">This reset link has expired.</Alert>
          <p className="center auth-foot">
            <Link to="/forgot-password">Request a new reset link</Link>
          </p>
        </>
      )}
      {status === 'valid' && (
        <>
          {error && <Alert kind="error">{error}</Alert>}
          <form onSubmit={onSubmit} noValidate>
            <Field label="New Password" type="password" value={form.password} onChange={(e) => setForm({ ...form, password: e.target.value })} error={fields.password} autoComplete="new-password" required />
            <PasswordChecklist password={form.password} />
            <Field label="Confirm New Password" type="password" value={form.confirm_password} onChange={(e) => setForm({ ...form, confirm_password: e.target.value })} error={fields.confirm_password} autoComplete="new-password" required />
            <button className="btn p full" type="submit" disabled={busy}>
              {busy ? 'Saving…' : 'Set New Password'}
            </button>
          </form>
        </>
      )}
    </AuthLayout>
  )
}
