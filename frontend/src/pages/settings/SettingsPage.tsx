import { NavLink, Outlet } from 'react-router'

const tabs = [
  { to: '/settings/profile', label: 'Profile' },
  { to: '/settings/github', label: 'GitHub' },
  { to: '/settings/local-repositories', label: 'Local Repositories' },
  { to: '/settings/ai-providers', label: 'AI Providers' },
]

/** MK3: Profile and Settings, with one tab per area. */
export default function SettingsPage() {
  return (
    <>
      <div className="top">
        <b>Profile and Settings</b>
      </div>
      <div className="content">
        <h1>Profile and Settings</h1>
        <div className="tabs" role="tablist">
          {tabs.map((t) => (
            <NavLink key={t.to} to={t.to} role="tab" className={({ isActive }) => `tab${isActive ? ' active' : ''}`}>
              {t.label}
            </NavLink>
          ))}
        </div>
        <Outlet />
      </div>
    </>
  )
}

export function ComingSoonTab({ name }: { name: string }) {
  return (
    <div className="card">
      <h3>{name}</h3>
      <p className="muted">This tab is built in a later milestone.</p>
    </div>
  )
}
