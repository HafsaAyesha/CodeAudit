import { NavLink, Outlet } from 'react-router'
import { useAuth } from '../auth/auth'
import { ConfirmButton } from '../components/ConfirmButton'
import { initials } from '../lib/format'

const nav = [
  { to: '/projects', label: 'Projects' },
  { to: '/settings', label: 'Profile and Settings' },
]

/** Sidebar + top bar shell shared by every signed-in page (mockups MK3 to MK9). */
export default function AppLayout() {
  const { user, logout } = useAuth()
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
            <NavLink key={item.to} to={item.to} className={({ isActive }) => `ni${isActive ? ' active' : ''}`}>
              {item.label}
            </NavLink>
          ))}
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
