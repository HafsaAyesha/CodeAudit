import type { ReactNode } from 'react'
import { BrowserRouter } from 'react-router'
import { AuthProvider } from '../../business/state/AuthProvider'
import { ThemeProvider } from './ThemeProvider'

/** Theme, routing and the signed-in user, around the whole application. */
export function AppProviders({ children }: { children: ReactNode }) {
  return (
    <ThemeProvider>
      <BrowserRouter>
        <AuthProvider>{children}</AuthProvider>
      </BrowserRouter>
    </ThemeProvider>
  )
}
