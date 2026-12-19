import { useEffect, useState, type FormEvent } from 'react'
import { Link, useLocation, useNavigate } from 'react-router'
import { authService } from '../../../business/services/auth'
import { useSubmit } from '../../../business/hooks/useForm'
import { Alert } from '../../components/Alert'
import { Field } from '../../components/Field'
import { AuthLayout } from '../../layouts/AuthLayout'

type LocationState = { email?: string; notice?: string } | null

const RESEND_SECONDS = 60

/** Sign-up step 2: enter the 6-digit code emailed after registering, then log in. */
export default function VerifyEmailPage() {
  const navigate = useNavigate()
  const state = useLocation().state as LocationState
  const [email, setEmail] = useState(state?.email ?? '')
  const [code, setCode] = useState('')
  const [notice, setNotice] = useState<string | null>(state?.notice ?? null)
  const [wait, setWait] = useState(state?.email ? RESEND_SECONDS : 0)
  const verify = useSubmit()
  const resend = useSubmit()

  useEffect(() => {
    if (wait <= 0) return
    const t = setTimeout(() => setWait((w) => w - 1), 1000)
    return () => clearTimeout(t)
  }, [wait])

  async function onSubmit(e: FormEvent) {
    e.preventDefault()
    setNotice(null)
    const bad: Record<string, string> = {}
    if (!/^\S+@\S+\.\S+$/.test(email)) bad.email = 'Please enter a valid email address.'
    if (!/^\d{6}$/.test(code.trim())) bad.code = 'Enter the 6-digit code from the email.'
    if (Object.keys(bad).length) {
      verify.setFields(bad)
      return
    }
    const res = await verify.run(() => authService.verifyEmail({ email, code: code.trim() }))
    if (res) navigate('/login', { replace: true, state: { notice: res.message } })
  }

  async function onResend() {
    setNotice(null)
    if (!/^\S+@\S+\.\S+$/.test(email)) {
      verify.setFields({ email: 'Please enter a valid email address.' })
      return
    }
    const res = await resend.run(() => authService.resendVerification(email))
    if (res) {
      setNotice(res.message)
      setWait(RESEND_SECONDS)
    }
  }

  const error = verify.fields.code ? null : verify.error ?? resend.error

  return (
    <AuthLayout
      footer={
        <>
          Already verified? <Link to="/login">Log in</Link>
        </>
      }
    >
      <h1 className="auth-title">Verify your email</h1>
      <p className="muted" style={{ marginBottom: 20 }}>
        Enter the 6-digit code we sent to {state?.email ? <b>{state.email}</b> : 'your email'}. It expires in 15
        minutes.
      </p>
      {notice && <Alert kind="success">{notice}</Alert>}
      {error && <Alert kind="error">{error}</Alert>}
      <form onSubmit={onSubmit} noValidate>
        {!state?.email && (
          <Field label="Email" type="email" value={email} onChange={(e) => setEmail(e.target.value)} error={verify.fields.email} autoComplete="email" required />
        )}
        <Field
          label="Verification Code"
          value={code}
          onChange={(e) => setCode(e.target.value.replace(/\D/g, '').slice(0, 6))}
          error={verify.fields.code}
          inputMode="numeric"
          autoComplete="one-time-code"
          placeholder="000000"
          maxLength={6}
          required
        />
        <button className="btn p full" type="submit" disabled={verify.busy}>
          {verify.busy ? 'Verifying…' : 'Verify Email'}
        </button>
      </form>
      <p className="center auth-foot divided">
        Didn't get it?{' '}
        <button type="button" className="link" onClick={onResend} disabled={resend.busy || wait > 0}>
          {wait > 0 ? `Resend code in ${wait}s` : resend.busy ? 'Sending…' : 'Resend code'}
        </button>
      </p>
    </AuthLayout>
  )
}
