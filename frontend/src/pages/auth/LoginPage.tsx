import { useState, type FormEvent } from 'react'
import { Link, useLocation, useNavigate } from 'react-router'
import { authApi } from '../../api/auth'
import { errorDetail } from '../../api/client'
import { useAuth } from '../../auth/auth'
import { Alert } from '../../components/Alert'
import { Field } from '../../components/Field'
import { AuthLayout } from '../../layouts/AuthLayout'

type LocationState = { notice?: string; from?: string } | null

function formatTime(iso: string) {
  return new Date(iso).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })
}

export default function LoginPage() {
  const navigate = useNavigate()
  const location = useLocation()
  const state = location.state as LocationState
  const { setUser } = useAuth()
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [lockedUntil, setLockedUntil] = useState<string | null>(null)
  const [emailError, setEmailError] = useState<string | undefined>()

  async function onSubmit(e: FormEvent) {
    e.preventDefault()
    setError(null)
    setLockedUntil(null)
    if (!/^\S+@\S+\.\S+$/.test(email)) {
      setEmailError('Please enter a valid email address.')
      return
    }
    setEmailError(undefined)
    setBusy(true)
    try {
      const user = await authApi.login({ email, password })
      setUser(user)
      navigate(state?.from && state.from !== '/login' ? state.from : '/projects', { replace: true })
    } catch (err) {
      const detail = errorDetail(err)
      if (detail.code === 'locked' && typeof detail.locked_until === 'string') setLockedUntil(detail.locked_until)
      else setError(detail.fields?.email ?? detail.message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <AuthLayout>
      <h1 className="auth-title">Log in to CodeAudit</h1>
      {state?.notice && !error && !lockedUntil && <Alert kind="info">{state.notice}</Alert>}
      {error && <Alert kind="error">{error}</Alert>}
      {lockedUntil && (
        <Alert kind="error">
          Too many failed attempts. You can try again at {formatTime(lockedUntil)}, or{' '}
          <Link to="/forgot-password">reset your password</Link>.
        </Alert>
      )}
      <form onSubmit={onSubmit} noValidate>
        <Field label="Email" type="email" value={email} onChange={(e) => setEmail(e.target.value)} error={emailError} autoComplete="email" required />
        <div className="field-head">
          <span />
          <Link to="/forgot-password" className="small">
            Forgot password?
          </Link>
        </div>
        <Field label="Password" type="password" value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="current-password" required />
        <button className="btn p full" type="submit" disabled={busy}>
          {busy ? 'Logging in…' : 'Log In'}
        </button>
      </form>
      <p className="center auth-foot">
        New to CodeAudit? <Link to="/register">Create an account</Link>
      </p>
    </AuthLayout>
  )
}
