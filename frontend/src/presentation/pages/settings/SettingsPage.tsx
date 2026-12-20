import { NavLink, Outlet, useLocation } from 'react-router'
import { aiFixesEnabled } from '../../../business/rules/fixes'

const allTabs = [
  { to: '/settings/profile', label: 'Profile' },
  { to: '/settings/github', label: 'GitHub' },
  { to: '/settings/local-repositories', label: 'Local Repositories' },
  { to: '/settings/ai-providers', label: 'AI Providers' },
]

/** MK3: Profile and Settings, with one tab per area. */
export default function SettingsPage() {
  const { pathname } = useLocation()
  const aiFixes = aiFixesEnabled()
  const tabs = aiFixes ? allTabs : allTabs.filter((t) => t.to !== '/settings/ai-providers')
  const current = tabs.find((t) => pathname.startsWith(t.to))
  return (
    <>
      <div className="top crumbs">
        <span>Settings</span>
        {current && (
          <>
            <span aria-hidden="true">/</span>
            <b>{current.label}</b>
          </>
        )}
      </div>
      <div className="content">
        <header className="page-head">
          <h1>Profile and Settings</h1>
          <p>
            {aiFixes
              ? 'Manage your account, connected repositories and the AI providers used for fixes.'
              : 'Manage your account and connected repositories.'}
          </p>
        </header>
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

