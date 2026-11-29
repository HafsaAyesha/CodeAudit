import { useCallback, useEffect, useRef, useState, type ReactNode } from 'react'
import { authApi, meApi, type User } from '../api/auth'
import { SESSION_EXPIRED_EVENT } from '../api/client'
import { useTheme } from '../theme/theme'
import { AuthContext } from './auth'

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null)
  const [loading, setLoading] = useState(true)
  const [exitState, setExitState] = useState<{ notice?: string } | null>(null)
  const { setTheme } = useTheme()
  // Whether someone is signed in, readable from the 401 listener without re-subscribing.
  const signedIn = useRef(false)
  useEffect(() => {
    signedIn.current = user !== null
  }, [user])

  useEffect(() => {
    meApi
      .get()
      .then(setUser)
      .catch(() => setUser(null))
      .finally(() => setLoading(false))
  }, [])

  // Keep the UI theme in step with the saved application setting.
  useEffect(() => {
    if (user) setTheme(user.theme)
  }, [user, setTheme])

  // RequireAuth does the redirect once the user is gone, so the notice travels with it.
  // A separate navigate() lost the race with that redirect and dropped the notice.
  const endSession = useCallback((notice?: string) => {
    setExitState(notice ? { notice } : {})
    setUser(null)
  }, [])

  useEffect(() => {
    const onExpired = (e: Event) => {
      // A 401 only means a session ended if there was one. Without this, the start-up
      // check (/me while signed out) sent people from public pages, such as the reset
      // link, to Log In.
      if (!signedIn.current) return
      const expired = (e as CustomEvent<{ expired: boolean }>).detail?.expired
      endSession(expired ? 'Your session has expired.' : undefined)
    }
    window.addEventListener(SESSION_EXPIRED_EVENT, onExpired)
    return () => window.removeEventListener(SESSION_EXPIRED_EVENT, onExpired)
  }, [endSession])

  const logout = useCallback(async () => {
    try {
      await authApi.logout()
    } finally {
      endSession()
    }
  }, [endSession])

  const signIn = useCallback((u: User | null) => {
    setExitState(null)
    setUser(u)
  }, [])

  return (
    <AuthContext.Provider value={{ user, loading, setUser: signIn, logout, endSession, exitState }}>
      {children}
    </AuthContext.Provider>
  )
}
