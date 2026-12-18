import type { ReactNode } from 'react'

/** Decorative code sample for the brand panel. The findings below it are real CodeAudit rules. */
const CODE: { text: ReactNode; flag?: 'high' | 'medium' }[] = [
  { text: <><i>def</i> <u>load_user</u>(conn, name):</> },
  { text: <>    cur = conn.cursor()</> },
  { text: <>    cur.execute(<s>"... name = '%s'"</s> % name)</>, flag: 'high' },
  { text: <>    <i>return</i> cur.fetchone()</> },
  { text: '' },
  { text: <><i>def</i> <u>collect</u>(items, seen=[]):</>, flag: 'medium' },
  { text: <>    <i>for</i> item <i>in</i> items:</> },
  { text: <>        seen.append(item)</> },
  { text: <>    <i>return</i> seen</> },
]

/** Code being scanned, then the findings it produces (CSS animation, static when motion is reduced). */
function ScanIllustration() {
  return (
    <div className="auth-scan" aria-hidden="true">
      <div className="auth-scan-win">
        <div className="auth-scan-bar">
          <span />
          <span />
          <span />
          <em>app/users.py</em>
        </div>
        <div className="auth-scan-code">
          <div className="auth-scan-beam" />
          {CODE.map((line, i) => (
            <div key={i} className={`auth-ln${line.flag ? ` flag-${line.flag}` : ''}`}>
              <b>{i + 1}</b>
              <code>{line.text}</code>
            </div>
          ))}
        </div>
      </div>
      <div className="auth-scan-results">
        <div className="auth-res r1">
          <span className="auth-sev high">High</span>
          <span>SQL injection pattern</span>
          <em>users.py:3</em>
        </div>
        <div className="auth-res r2">
          <span className="auth-sev medium">Medium</span>
          <span>Mutable default argument</span>
          <em>users.py:6</em>
        </div>
      </div>
    </div>
  )
}

/** Split layout used by Register, Log In and password recovery (MK1, MK2): a brand panel on the
 * left and the form on the right. `footer` sits below the form, as the link to the other form
 * does in MK1 and MK2.1. */
export function AuthLayout({ children, footer }: { children: ReactNode; footer?: ReactNode }) {
  return (
    <div className="auth-page">
      <aside className="auth-aside">
        <div className="auth-brand">
          <div className="logo-text">
            <img src="/logo.png" alt="" width={36} height={36} />
            <span>
              Code<b>Audit</b>
            </span>
          </div>
        </div>
        <div className="auth-pitch">
          <p className="auth-headline">Audit Python repositories for bugs, security risks and architecture drift.</p>
          <p className="auth-tagline">Static analysis and validated fixes for Python</p>
        </div>
        <ScanIllustration />
        <ul className="auth-analysers" aria-label="Analysers">
          <li>Static Analysis</li>
          <li>ML Classifier</li>
          <li>Architecture Conformance</li>
          <li>SE Standards</li>
        </ul>
      </aside>
      <main className="auth-main">
        <div className="auth-col">
          <div className="auth-card">{children}</div>
          {footer && <p className="center auth-after">{footer}</p>}
        </div>
      </main>
    </div>
  )
}
