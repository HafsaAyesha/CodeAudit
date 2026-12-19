import { passwordChecks } from '../../business/rules/password'

/** Live list of the password rules, each marked as met or not while the user types. */
export function PasswordChecklist({ password, current }: { password: string; current?: string }) {
  return (
    <ul className="pw-checks" aria-label="Password requirements">
      {passwordChecks(password, current).map((c) => (
        <li key={c.label} className={c.met ? 'met' : undefined}>
          <svg viewBox="0 0 16 16" aria-hidden="true">
            {c.met ? <path d="M3.5 8.5l3 3 6-7" /> : <circle cx="8" cy="8" r="2.5" />}
          </svg>
          {c.label}
          <span className="sr-only">{c.met ? ' (met)' : ' (not met yet)'}</span>
        </li>
      ))}
    </ul>
  )
}
