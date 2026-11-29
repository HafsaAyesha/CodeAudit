import type { ReactNode } from 'react'

/** Centred card used by Register, Log In and password recovery (MK1, MK2). `footer` sits
 * below the card, as the link to the other form does in MK1 and MK2.1. */
export function AuthLayout({ children, footer }: { children: ReactNode; footer?: ReactNode }) {
  return (
    <div className="auth-page">
      <div className="auth-brand">
        <div className="logo-text">
          <img src="/logo.png" alt="" width={36} height={36} />
          <span>
            Code<b>Audit</b>
          </span>
        </div>
        <div className="muted">Static analysis and validated fixes for Python</div>
      </div>
      <div className="card auth-card">{children}</div>
      {footer && <p className="center">{footer}</p>}
    </div>
  )
}
