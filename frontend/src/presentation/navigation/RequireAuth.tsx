import { Navigate, Outlet, useLocation } from 'react-router'
import { useAuth } from '../../business/state/auth'

/** FR2.4: everything except Register, Log In and password recovery needs a session. */
export function RequireAuth() {
  const { user, loading, exitState } = useAuth()
  const location = useLocation()
  if (loading) return <div className="center-page muted">Loading…</div>
  if (!user) return <Navigate to="/login" replace state={exitState ?? { from: location.pathname }} />
  return <Outlet />
}

/** Signed-in users who open Log In or Register go straight to Projects. */
export function GuestOnly() {
  const { user, loading } = useAuth()
  if (loading) return <div className="center-page muted">Loading…</div>
  if (user) return <Navigate to="/projects" replace />
  return <Outlet />
}
