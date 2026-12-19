import { useState, type FormEvent } from 'react'
import { Link, useNavigate } from 'react-router'
import { authService } from '../../../business/services/auth'
import { Alert } from '../../components/Alert'
import { Field } from '../../components/Field'
import { PasswordChecklist } from '../../components/PasswordChecklist'
import { useSubmit } from '../../../business/hooks/useForm'
import { AuthLayout } from '../../layouts/AuthLayout'

export default function RegisterPage() {
  const navigate = useNavigate()
  const [form, setForm] = useState({ full_name: '', email: '', password: '', confirm_password: '' })
  const { busy, error, fields, run, setFields } = useSubmit()
  const set = (k: keyof typeof form) => (e: React.ChangeEvent<HTMLInputElement>) =>
    setForm({ ...form, [k]: e.target.value })

  async function onSubmit(e: FormEvent) {
    e.preventDefault()
    if (form.password !== form.confirm_password) {
      setFields({ confirm_password: 'Passwords do not match.' })
      return
    }
    const created = await run(() => authService.register(form))
    if (created) navigate('/verify-email', { state: { email: form.email, notice: 'Account created. We sent a 6-digit code to your email.' } })
  }

  return (
    <AuthLayout
      footer={
        <>
          Already have an account? <Link to="/login">Log in</Link>
        </>
      }
    >
      <h1 className="auth-title">Create your CodeAudit account</h1>
      <p className="auth-sub">It takes a minute. You'll confirm your email with a 6-digit code.</p>
      {error && <Alert kind="error">{error}</Alert>}
      <form onSubmit={onSubmit} noValidate>
        <Field label="Full Name" value={form.full_name} onChange={set('full_name')} maxLength={100} error={fields.full_name} autoComplete="name" required />
        <Field label="Email" type="email" value={form.email} onChange={set('email')} error={fields.email} autoComplete="email" required />
        <Field label="Password" type="password" value={form.password} onChange={set('password')} error={fields.password} autoComplete="new-password" required />
        <PasswordChecklist password={form.password} />
        <Field label="Confirm Password" type="password" value={form.confirm_password} onChange={set('confirm_password')} error={fields.confirm_password} autoComplete="new-password" required />
        <button className="btn p full" type="submit" disabled={busy}>
          {busy ? 'Creating account…' : 'Create Account'}
        </button>
      </form>
      <p className="help center">You can connect GitHub later. It isn't needed to sign up.</p>
    </AuthLayout>
  )
}
