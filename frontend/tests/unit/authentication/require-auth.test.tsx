// Module 1 unit tests (new): the route guards on their own, with the auth state supplied directly.
// RequireAuth (FR2.4) keeps signed-out visitors out of protected pages; GuestOnly sends signed-in
// users from Log In and Register to Projects.
import { render, screen } from '@testing-library/react'
import { MemoryRouter, Route, Routes, useLocation } from 'react-router'
import { describe, expect, it } from 'vitest'
import type { User } from '../../../src/business/entities/auth'
import { AuthContext, type AuthState } from '../../../src/business/state/auth'
import { GuestOnly, RequireAuth } from '../../../src/presentation/navigation/RequireAuth'

const sara: User = { id: 1, full_name: 'Sara Ahmed', email: 'sara@example.com', theme: 'LIGHT', default_findings_filters: null }

function state(overrides: Partial<AuthState>): AuthState {
  return { user: null, loading: false, setUser: () => {}, logout: async () => {}, endSession: () => {}, exitState: null, ...overrides }
}

function LoginProbe() {
  const location = useLocation()
  return (
    <>
      <h1>Log In page</h1>
      <output data-testid="login-state">{JSON.stringify(location.state)}</output>
    </>
  )
}

function renderAt(path: string, auth: AuthState) {
  return render(
    <AuthContext.Provider value={auth}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route element={<GuestOnly />}>
            <Route path="/login" element={<LoginProbe />} />
          </Route>
          <Route element={<RequireAuth />}>
            <Route path="/projects" element={<h1>Projects page</h1>} />
            <Route path="/settings" element={<h1>Settings page</h1>} />
          </Route>
        </Routes>
      </MemoryRouter>
    </AuthContext.Provider>,
  )
}

describe('RequireAuth (FR2.4)', () => {
  it('shows a loading state while the session is being checked', () => {
    renderAt('/projects', state({ loading: true }))
    expect(screen.getByText('Loading…')).toBeInTheDocument()
    expect(screen.queryByText('Projects page')).not.toBeInTheDocument()
  })

  // ATC-09
  it('sends a signed-out visitor to Log In and remembers the page they asked for', () => {
    renderAt('/settings', state({ user: null }))
    expect(screen.getByRole('heading', { name: 'Log In page' })).toBeInTheDocument()
    expect(screen.getByTestId('login-state')).toHaveTextContent('{"from":"/settings"}')
  })

  it('passes the end-of-session notice to Log In instead of the page', () => {
    renderAt('/projects', state({ user: null, exitState: { notice: 'Your session has expired.' } }))
    expect(screen.getByTestId('login-state')).toHaveTextContent('{"notice":"Your session has expired."}')
  })

  it('shows the protected page to a signed-in user', () => {
    renderAt('/projects', state({ user: sara }))
    expect(screen.getByRole('heading', { name: 'Projects page' })).toBeInTheDocument()
  })
})

describe('GuestOnly', () => {
  it('shows Log In to a signed-out visitor', () => {
    renderAt('/login', state({ user: null }))
    expect(screen.getByRole('heading', { name: 'Log In page' })).toBeInTheDocument()
  })

  it('sends a signed-in user from Log In to Projects', () => {
    renderAt('/login', state({ user: sara }))
    expect(screen.getByRole('heading', { name: 'Projects page' })).toBeInTheDocument()
  })

  it('shows a loading state while the session is being checked', () => {
    renderAt('/login', state({ loading: true }))
    expect(screen.getByText('Loading…')).toBeInTheDocument()
  })
})
