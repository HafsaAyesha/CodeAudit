import { useState, type FormEvent } from 'react'
import { Link } from 'react-router'
import { authService } from '../../../business/services/auth'
import { Alert } from '../../components/Alert'
import { Field } from '../../components/Field'
import { useSubmit } from '../../../business/hooks/useForm'
import { AuthLayout } from '../../layouts/AuthLayout'

export default function ForgotPasswordPage() {
  const [email, setEmail] = useState('')
  const [sent, setSent] = useState<string | null>(null)
  const { busy, error, fields, run, setFields } = useSubmit()

  async function onSubmit(e: FormEvent) {
    e.preventDefault()
    if (!/^\S+@\S+\.\S+$/.test(email)) {
      setFields({ email: 'Please enter a valid email address.' })
      return
    }
    const res = await run(() => authService.forgotPassword(email))
    if (res) setSent(res.message)
  }

  return (
    <AuthLayout>
      <h1 className="auth-title">Reset your password</h1>
      <p className="muted" style={{ marginBottom: 20 }}>
        Enter the email address of your CodeAudit account. If it's registered, we'll send a reset link that works once
        and expires in 30 minutes.
      </p>
      {error && <Alert kind="error">{error}</Alert>}
      {sent && <Alert kind="success">{sent}</Alert>}
      <form onSubmit={onSubmit} noValidate>
        <Field label="Email" type="email" value={email} onChange={(e) => setEmail(e.target.value)} error={fields.email} autoComplete="email" required />
        <button className="btn p full" type="submit" disabled={busy}>
          {busy ? 'Sending…' : 'Send Reset Link'}
        </button>
      </form>
      <p className="center auth-foot divided">
        <Link to="/login">&larr; Back to Log In</Link>
      </p>
    </AuthLayout>
  )
}
