import { NavLink, Outlet } from 'react-router'
import { useTheme } from '../theme/theme'

const nav = [
  { to: '/projects', label: 'Projects' },
  { to: '/settings', label: 'Profile and Settings' },
]

/** Sidebar + top bar shell shared by every signed-in page (mockups MK3 to MK9). */
export default function AppLayout() {
  const { theme, setTheme } = useTheme()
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
        <div className="user">
          <button
            type="button"
            className="btn sm"
            onClick={() => setTheme(theme === 'LIGHT' ? 'DARK' : 'LIGHT')}
          >
            {theme === 'LIGHT' ? 'Dark theme' : 'Light theme'}
          </button>
        </div>
      </aside>
      <div className="main">
        <Outlet />
      </div>
    </div>
  )
}
