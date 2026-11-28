import { NavLink, Outlet, useMatch } from 'react-router'
import { useAuth } from '../auth/auth'
import { ConfirmButton } from '../components/ConfirmButton'
import { initials } from '../lib/format'

const nav = [
  { to: '/projects', label: 'Projects', end: true },
  { to: '/settings', label: 'Profile and Settings', end: false },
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
              {item.label}
            </NavLink>
          ))}
          {projectId && (
            <>
              <div className="grp">PROJECT</div>
              <NavLink to={`/projects/${projectId}`} end className={cls}>
                Dashboard
              </NavLink>
              <NavLink to={`/projects/${projectId}/findings`} className={cls}>
                Findings
              </NavLink>
              <NavLink to={`/projects/${projectId}/fixes`} className={cls}>
                AI Fixes
              </NavLink>
              <NavLink to={`/projects/${projectId}/scans`} className={cls}>
                Scans
              </NavLink>
              <NavLink to={`/projects/${projectId}/settings`} className={cls}>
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
              <ConfirmButton label="Log Out" question="Log out?" className="btn sm" onConfirm={logout} />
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
