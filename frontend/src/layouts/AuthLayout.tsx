import type { ReactNode } from 'react'

/** Centred card used by Register, Log In and password recovery (MK1, MK2). */
export function AuthLayout({ children }: { children: ReactNode }) {
  return (
    <div className="auth-page">
      <div className="auth-brand">
        <img src="/logo.png" alt="" width={40} height={40} />
        <div className="logo-text">
          Code<b>Audit</b>
        </div>
        <div className="muted">Static analysis and validated fixes for Python</div>
      </div>
      <div className="card auth-card">{children}</div>
    </div>
  )
}
