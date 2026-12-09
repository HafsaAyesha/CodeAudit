import type { ReactNode } from 'react'
import { NavLink, Outlet, useMatch } from 'react-router'
import { useAuth } from '../../business/state/auth'
import { ConfirmButton } from '../components/ConfirmButton'
import { initials } from '../components/format'

// Sidebar icons from the mockups (MK3.1, MK6.1).
const ICONS: Record<string, ReactNode> = {
  projects: <path d="M3 7h6l2 2h10v10H3z" />,
  profile: (
    <>
      <circle cx="12" cy="8" r="4" />
      <path d="M4 21c1-4 4-6 8-6s7 2 8 6" />
    </>
  ),
  dashboard: (
    <>
      <rect x="3" y="3" width="7" height="7" />
      <rect x="14" y="3" width="7" height="7" />
      <rect x="3" y="14" width="7" height="7" />
      <rect x="14" y="14" width="7" height="7" />
    </>
  ),
  findings: <path d="M12 3l9 16H3zM12 10v4M12 17v.5" />,
  scans: (
    <>
      <circle cx="12" cy="12" r="9" />
      <path d="M12 7v5l3 2" />
    </>
  ),
  settings: (
    <>
      <circle cx="12" cy="12" r="3" />
      <path d="M12 2v3M12 19v3M2 12h3M19 12h3M5 5l2 2M17 17l2 2M5 19l2-2M17 7l2-2" />
    </>
  ),
  logout: <path d="M9 21H4V3h5M16 17l5-5-5-5M21 12H9" />,
}

function Icon({ name }: { name?: string }) {
  return (
    <svg viewBox="0 0 24 24" aria-hidden="true">
      {name ? ICONS[name] : null}
    </svg>
  )
}

const nav = [
  { to: '/projects', label: 'Projects', end: true, icon: 'projects' },
  { to: '/settings', label: 'Profile and Settings', end: false, icon: 'profile' },
]

/** Sidebar + main area shared by every signed-in page (FR4.1). */
export default function AppLayout() {
  const { user, logout } = useAuth()
  const match = useMatch('/projects/:projectId/*')
  const projectId = match && /^\d+$/.test(match.params.projectId ?? '') ? match.params.projectId : null
  const cls = ({ isActive }: { isActive: boolean }) => `ni${isActive ? ' active' : ''}`

  return (
    <div className="app">
      <aside className="side">
        <div className="logo">
          <img src="/logo.png" alt="" width={28} height={28} />
          <span>
            Code<b>Audit</b>
          </span>
        </div>
        <nav className="nav">
          {nav.map((item) => (
            <NavLink key={item.to} to={item.to} end={item.end} className={cls}>
              <Icon name={item.icon} />
              {item.label}
            </NavLink>
          ))}
          {projectId && (
            <>
              <div className="grp">PROJECT</div>
              <NavLink to={`/projects/${projectId}`} end className={cls}>
                <Icon name="dashboard" />
                Dashboard
              </NavLink>
              <NavLink to={`/projects/${projectId}/findings`} className={cls}>
                <Icon name="findings" />
                Findings
              </NavLink>
              <NavLink to={`/projects/${projectId}/fixes`} className={cls}>
                <Icon />
                AI Fixes
              </NavLink>
              <NavLink to={`/projects/${projectId}/scans`} className={cls}>
                <Icon name="scans" />
                Scans
              </NavLink>
              <NavLink to={`/projects/${projectId}/settings`} className={cls}>
                <Icon name="settings" />
                Settings
              </NavLink>
            </>
          )}
        </nav>
        {user && (
          <div className="user">
            <div className="row" style={{ gap: 10 }}>
              <div className="av">{initials(user.full_name)}</div>
              <div style={{ minWidth: 0 }}>
                <div className="b ellipsis">{user.full_name}</div>
                <div className="help ellipsis" style={{ margin: 0 }}>
                  {user.email}
                </div>
              </div>
            </div>
            <div style={{ marginTop: 10 }}>
              <ConfirmButton
                label={
                  <>
                    <Icon name="logout" />
                    Log Out
                  </>
                }
                confirmLabel="Log Out"
                question="Log out?"
                className="btn sm"
                triggerClassName="ni side-logout"
                onConfirm={logout}
              />
            </div>
          </div>
        )}
      </aside>
      <div className="main">
        <Outlet />
      </div>
    </div>
  )
}
