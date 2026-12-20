import { useEffect, useRef, useState, type FormEvent, type KeyboardEvent } from 'react'
import { Link } from 'react-router'
import { aiFixesEnabled } from '../../../business/rules/fixes'
import type { FindingStatus, Severity, Theme } from '../../../business/entities/auth'
import { meService } from '../../../business/services/auth'
import { useAuth } from '../../../business/state/auth'
import { Alert } from '../../components/Alert'
import { Field } from '../../components/Field'
import { PasswordChecklist } from '../../components/PasswordChecklist'
import { useSubmit } from '../../../business/hooks/useForm'
import { initials } from '../../components/format'
import { useTheme } from '../../../business/state/theme'

const SEVERITIES: Severity[] = ['CRITICAL', 'HIGH', 'MEDIUM', 'LOW']
const STATUSES: FindingStatus[] = ['OPEN', 'IGNORED', 'FIXED']
// UI-1: light and dark. An older saved System setting shows as the theme it gives now.
const THEMES: Theme[] = ['LIGHT', 'DARK']
const shownTheme = (t: Theme): Theme =>
  t !== 'SYSTEM' ? t : document.documentElement.dataset.theme === 'dark' ? 'DARK' : 'LIGHT'
const title = (s: string) => s.charAt(0) + s.slice(1).toLowerCase()

function ProfileCard() {
  const { user, setUser } = useAuth()
  const [form, setForm] = useState({ full_name: user!.full_name, email: user!.email, current_password: '' })
  const [saved, setSaved] = useState(false)
  const { busy, error, fields, run } = useSubmit()
  const emailChanged = form.email.trim().toLowerCase() !== user!.email

  async function onSubmit(e: FormEvent) {
    e.preventDefault()
    setSaved(false)
    const updated = await run(() =>
      meService.updateProfile({
        full_name: form.full_name,
        email: form.email,
        current_password: emailChanged ? form.current_password : undefined,
      }),
    )
    if (updated) {
      setUser(updated)
      setForm({ full_name: updated.full_name, email: updated.email, current_password: '' })
      setSaved(true)
    }
  }

  return (
    <form className="card" onSubmit={onSubmit} noValidate>
      <div className="card-head">
        <div className="av md">{initials(user!.full_name)}</div>
        <div>
          <h3>Profile</h3>
          <p>Your name and the email address you log in with.</p>
        </div>
      </div>
      {error && <Alert kind="error">{error}</Alert>}
      {saved && <Alert kind="success">Profile updated.</Alert>}
      <div className="grid2">
        <Field label="Full Name" value={form.full_name} maxLength={100} onChange={(e) => setForm({ ...form, full_name: e.target.value })} error={fields.full_name} />
        <Field label="Email" type="email" value={form.email} onChange={(e) => setForm({ ...form, email: e.target.value })} error={fields.email} />
      </div>
      {emailChanged && (
        <Field label="Current Password" type="password" value={form.current_password} onChange={(e) => setForm({ ...form, current_password: e.target.value })} error={fields.current_password} help="Required to change your email" autoComplete="current-password" />
      )}
      <button className="btn p" type="submit" disabled={busy}>
        Save Changes
      </button>
    </form>
  )
}

function PasswordCard() {
  const empty = { current_password: '', new_password: '', confirm_password: '' }
  const [form, setForm] = useState(empty)
  const [saved, setSaved] = useState(false)
  const { busy, error, fields, run, setFields } = useSubmit()

  async function onSubmit(e: FormEvent) {
    e.preventDefault()
    setSaved(false)
    if (form.new_password !== form.confirm_password) {
      setFields({ confirm_password: 'Passwords do not match.' })
      return
    }
    const res = await run(() => meService.changePassword(form))
    if (res) {
      setForm(empty)
      setSaved(true)
    }
  }

  return (
    <form className="card" onSubmit={onSubmit} noValidate>
      <div className="card-head">
        <div>
          <h3>Change password</h3>
          <p>Enter your current password to set a new one.</p>
        </div>
      </div>
      {error && <Alert kind="error">{error}</Alert>}
      {saved && <Alert kind="success">Password changed.</Alert>}
      <Field label="Current Password" type="password" value={form.current_password} onChange={(e) => setForm({ ...form, current_password: e.target.value })} error={fields.current_password} autoComplete="current-password" />
      <div className="grid2">
        <Field label="New Password" type="password" placeholder="Enter a new password" value={form.new_password} onChange={(e) => setForm({ ...form, new_password: e.target.value })} error={fields.new_password} autoComplete="new-password" />
        <Field label="Confirm New Password" type="password" placeholder="Repeat the new password" value={form.confirm_password} onChange={(e) => setForm({ ...form, confirm_password: e.target.value })} error={fields.confirm_password} autoComplete="new-password" />
      </div>
      <PasswordChecklist password={form.new_password} current={form.current_password} />
      <button className="btn p" type="submit" disabled={busy}>
        Change Password
      </button>
    </form>
  )
}

function SettingsCard() {
  const { user, setUser } = useAuth()
  const { setTheme } = useTheme()
  const [theme, setLocalTheme] = useState<Theme>(shownTheme(user!.theme))
  const [filters, setFilters] = useState(user!.default_findings_filters ?? { severity: [], status: [] })
  const [saved, setSaved] = useState(false)
  const { busy, error, run } = useSubmit()

  // A theme option shows at once; Save keeps it. Leaving without saving goes back to the
  // saved theme.
  const savedTheme = useRef(user!.theme)
  useEffect(() => {
    savedTheme.current = user!.theme
  }, [user])
  useEffect(() => () => setTheme(savedTheme.current), [setTheme])
  function pickTheme(t: Theme) {
    setLocalTheme(t)
    setTheme(t)
    setSaved(false)
  }

  function toggle<T extends string>(list: T[], value: T): T[] {
    return list.includes(value) ? list.filter((v) => v !== value) : [...list, value]
  }

  async function onSubmit(e: FormEvent) {
    e.preventDefault()
    setSaved(false)
    const updated = await run(() => meService.updateSettings({ theme, default_findings_filters: filters }))
    if (updated) {
      setUser(updated)
      setTheme(updated.theme)
      setSaved(true)
    }
  }

  // Arrow keys move between the theme options, as in any radio group.
  const onThemeKey = (e: KeyboardEvent<HTMLDivElement>) => {
    const step = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[e.key]
    if (!step) return
    e.preventDefault()
    const next = THEMES[(THEMES.indexOf(theme) + step + THEMES.length) % THEMES.length]
    pickTheme(next)
    const buttons = e.currentTarget.querySelectorAll('button')
    buttons[THEMES.indexOf(next)].focus()
  }

  return (
    <form className="card" onSubmit={onSubmit}>
      <div className="card-head">
        <div>
          <h3>Application settings</h3>
          <p>How CodeAudit looks, and which findings you see first.</p>
        </div>
      </div>
      {error && <Alert kind="error">{error}</Alert>}
      {saved && <Alert kind="success">Settings saved.</Alert>}
      <div className="setting">
        <div className="setting-t">
          <div className="b" id="theme-label">Theme</div>
          <p>Applies straight away. Save to keep it.</p>
        </div>
        <div className="seg" role="radiogroup" aria-labelledby="theme-label" onKeyDown={onThemeKey}>
          {THEMES.map((t) => (
            <button key={t} type="button" role="radio" aria-checked={theme === t} tabIndex={theme === t ? 0 : -1} className={theme === t ? 'on' : ''} onClick={() => pickTheme(t)}>
              {title(t)}
            </button>
          ))}
        </div>
      </div>
      <div className="setting stacked">
        <div className="setting-t">
          <div className="b">Default findings filters</div>
          <p>
            Pre-selected each time you open a project's Findings list. You can still change them there. Leave a group
            empty to show all.
          </p>
        </div>
        <div className="filter-rows">
          <span className="filter-l" id="sev-label">
            Severity
          </span>
          <div className="row wrap" style={{ gap: 8 }} role="group" aria-labelledby="sev-label">
            {SEVERITIES.map((s) => (
              <button key={s} type="button" className={`toggle-chip${filters.severity.includes(s) ? ' on' : ''}`} aria-pressed={filters.severity.includes(s)} onClick={() => setFilters({ ...filters, severity: toggle(filters.severity, s) })}>
                {title(s)}
              </button>
            ))}
          </div>
          <span className="filter-l" id="status-label">
            Status
          </span>
          <div className="row wrap" style={{ gap: 8 }} role="group" aria-labelledby="status-label">
            {STATUSES.map((s) => (
              <button key={s} type="button" className={`toggle-chip${filters.status.includes(s) ? ' on' : ''}`} aria-pressed={filters.status.includes(s)} onClick={() => setFilters({ ...filters, status: toggle(filters.status, s) })}>
                {title(s)}
              </button>
            ))}
          </div>
        </div>
      </div>
      {aiFixesEnabled() && (
        <p className="help" style={{ margin: '4px 0 16px' }}>
          API keys for AI fixes are on the <Link to="/settings/ai-providers">AI Providers</Link> tab.
        </p>
      )}
      <button className="btn p" type="submit" disabled={busy}>
        Save Settings
      </button>
    </form>
  )
}

const WORK_RUNNING = 'Wait for running jobs to finish before deleting your account.'

function DangerCard() {
  const { endSession } = useAuth()
  const [open, setOpen] = useState(false)
  const [password, setPassword] = useState('')
  const [typed, setTyped] = useState('')
  const { busy, error, fields, run, setError } = useSubmit()

  // E3.8: tell the user straight away when a job is still running.
  async function onStart() {
    const res = await run(() => meService.runningJobs())
    if (!res) return
    if (res.running) setError(WORK_RUNNING)
    else setOpen(true)
  }

  async function onDelete(e: FormEvent) {
    e.preventDefault()
    const res = await run(() => meService.deleteAccount(password))
    if (res) {
      endSession('Your account has been deleted.')
    }
  }

  return (
    <div className="card danger">
      <h3 className="danger-t">Danger zone</h3>
      <p className="muted" style={{ marginBottom: 12 }}>
        Permanently delete your account, projects, uploads, scan history and findings. Your stored API keys are deleted
        too. Not available while a scan, fix generation, validation or Pull Request creation is running. Remove the GitHub App installation on GitHub
        separately. This cannot be undone.
      </p>
      {error && <Alert kind="error">{error}</Alert>}
      {!open ? (
        <button className="btn d" type="button" onClick={onStart} disabled={busy}>
          Delete Account
        </button>
      ) : (
        <form onSubmit={onDelete} noValidate>
          <Field label="Password" type="password" value={password} onChange={(e) => setPassword(e.target.value)} error={fields.password} autoComplete="current-password" />
          <Field label='Type "DELETE" to confirm' value={typed} onChange={(e) => setTyped(e.target.value)} autoComplete="off" />
          <div className="row">
            <button className="btn d" type="submit" disabled={busy || !password || typed !== 'DELETE'}>
              Permanently Delete Account
            </button>
            <button className="btn" type="button" onClick={() => setOpen(false)}>
              Cancel
            </button>
          </div>
        </form>
      )}
    </div>
  )
}

/** MK3.1 Profile tab: FR3.1 to FR3.6. Log Out (FR3.5) is in the sidebar on every page (UI-3). */
export default function ProfileTab() {
  return (
    <div className="stack">
      <ProfileCard />
      <PasswordCard />
      <SettingsCard />
      <DangerCard />
    </div>
  )
}
