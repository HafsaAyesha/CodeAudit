import { createContext, useContext } from 'react'
import type { User } from '../entities/auth'

export type AuthState = {
  user: User | null
  loading: boolean
  setUser: (u: User | null) => void
  logout: () => Promise<void>
  /** Ends the signed-in state and sends the user to Log In, optionally with a notice. */
  endSession: (notice?: string) => void
  /** Log In state for the redirect after endSession, or null after an ordinary visit. */
  exitState: { notice?: string } | null
}

export const AuthContext = createContext<AuthState>({
  user: null,
  loading: true,
  setUser: () => {},
  logout: async () => {},
  endSession: () => {},
  exitState: null,
})

export const useAuth = () => useContext(AuthContext)
