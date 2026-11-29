import { useCallback, useEffect, useRef, useState, type ReactNode } from 'react'
import { useNavigate } from 'react-router'
import { authApi, meApi, type User } from '../api/auth'
import { SESSION_EXPIRED_EVENT } from '../api/client'
import { useTheme } from '../theme/theme'
import { AuthContext } from './auth'

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null)
  const [loading, setLoading] = useState(true)
  const navigate = useNavigate()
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

  useEffect(() => {
    const onExpired = (e: Event) => {
      // A 401 only means a session ended if there was one. Without this, the start-up
      // check (/me while signed out) sent people from public pages, such as the reset
      // link, to Log In.
      if (!signedIn.current) return
      const expired = (e as CustomEvent<{ expired: boolean }>).detail?.expired
      setUser(null)
      navigate('/login', {
        replace: true,
        state: expired ? { notice: 'Your session has expired.' } : undefined,
      })
    }
    window.addEventListener(SESSION_EXPIRED_EVENT, onExpired)
    return () => window.removeEventListener(SESSION_EXPIRED_EVENT, onExpired)
  }, [navigate])

  const logout = useCallback(async () => {
    try {
      await authApi.logout()
    } finally {
      setUser(null)
      navigate('/login', { replace: true })
    }
  }, [navigate])

  return <AuthContext.Provider value={{ user, loading, setUser, logout }}>{children}</AuthContext.Provider>
}
