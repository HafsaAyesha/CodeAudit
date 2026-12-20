import { useState, type ReactNode } from 'react'
import { NavLink, Outlet, useMatch } from 'react-router'
import { useAuth } from '../../business/state/auth'
import { loadSidebarCollapsed, saveSidebarCollapsed } from '../../business/services/preferences'
import { aiFixesEnabled } from '../../business/rules/fixes'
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
  collapse: (
    <>
      <rect x="3" y="4" width="18" height="16" rx="2" />
      <path d="M9 4v16M15 10l-2 2 2 2" />
    </>
  ),
  expand: (
    <>
      <rect x="3" y="4" width="18" height="16" rx="2" />
      <path d="M9 4v16M13 10l2 2-2 2" />
    </>
  ),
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
  const [collapsed, setCollapsed] = useState(loadSidebarCollapsed)
  function toggleSidebar() {
    setCollapsed((c) => {
      saveSidebarCollapsed(!c)
      return !c
    })
  }
  // In the collapsed rail only icons show, so each link keeps its name as a tooltip.
  const tip = (label: string) => (collapsed ? label : undefined)

  return (
    <div className={`app${collapsed ? ' side-collapsed' : ''}`}>
      <aside className="side" aria-label="Main navigation">
        <div className="logo">
          <img src="/logo.png" alt="" width={28} height={28} />
          <span className="side-label">
            Code<b>Audit</b>
          </span>
          <button
            type="button"
            className="side-toggle"
            onClick={toggleSidebar}
            aria-label={collapsed ? 'Expand sidebar' : 'Collapse sidebar'}
            aria-expanded={!collapsed}
            title={collapsed ? 'Expand sidebar' : 'Collapse sidebar'}
          >
            <Icon name={collapsed ? 'expand' : 'collapse'} />
          </button>
        </div>
        <nav className="nav">
          {nav.map((item) => (
            <NavLink key={item.to} to={item.to} end={item.end} className={cls} title={tip(item.label)}>
              <Icon name={item.icon} />
              <span className="side-label">{item.label}</span>
            </NavLink>
          ))}
          {projectId && (
            <>
              <div className="grp">PROJECT</div>
              <NavLink to={`/projects/${projectId}`} end className={cls} title={tip('Dashboard')}>
                <Icon name="dashboard" />
                <span className="side-label">Dashboard</span>
              </NavLink>
              <NavLink to={`/projects/${projectId}/findings`} className={cls} title={tip('Findings')}>
                <Icon name="findings" />
                <span className="side-label">Findings</span>
              </NavLink>
              {aiFixesEnabled() && (
                <NavLink to={`/projects/${projectId}/fixes`} className={cls} title={tip('AI Fixes')}>
                  <Icon />
                  <span className="side-label">AI Fixes</span>
                </NavLink>
              )}
              <NavLink to={`/projects/${projectId}/scans`} className={cls} title={tip('Scans')}>
                <Icon name="scans" />
                <span className="side-label">Scans</span>
              </NavLink>
              <NavLink to={`/projects/${projectId}/settings`} className={cls} title={tip('Settings')}>
                <Icon name="settings" />
                <span className="side-label">Settings</span>
              </NavLink>
            </>
          )}
        </nav>
        {user && (
          <div className="user">
            <div className="user-row" title={tip(`${user.full_name} (${user.email})`)}>
              <div className="av">{initials(user.full_name)}</div>
              <div className="side-label" style={{ minWidth: 0 }}>
                <div className="b ellipsis">{user.full_name}</div>
                <div className="help ellipsis" style={{ margin: 0 }}>
                  {user.email}
                </div>
              </div>
            </div>
            <ConfirmButton
              dialog
              label={
                <>
                  <span className="side-ico">
                    <Icon name="logout" />
                  </span>
                  <span className="side-label">Log Out</span>
                </>
              }
              confirmLabel="Log Out"
              question="Log out of CodeAudit?"
              detail="You can log back in at any time."
              className="btn p"
              triggerClassName="ni side-logout"
              onConfirm={logout}
            />
          </div>
        )}
      </aside>
      <div className="main">
        <Outlet />
      </div>
    </div>
  )
}
