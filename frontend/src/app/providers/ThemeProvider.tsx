import { useEffect, useState, type ReactNode } from 'react'
import { ThemeContext, type Theme } from '../../business/state/theme'
import { loadSavedTheme, saveTheme } from '../../business/services/preferences'

function resolve(theme: Theme): 'light' | 'dark' {
  if (theme !== 'SYSTEM') return theme === 'DARK' ? 'dark' : 'light'
  return window.matchMedia?.('(prefers-color-scheme: dark)').matches ? 'dark' : 'light'
}

export function ThemeProvider({ children }: { children: ReactNode }) {
  const [theme, setTheme] = useState<Theme>(
    () => loadSavedTheme() ?? 'LIGHT',
  )
  useEffect(() => {
    document.documentElement.dataset.theme = resolve(theme)
    saveTheme(theme)
    if (theme !== 'SYSTEM' || !window.matchMedia) return
    // System follows the operating system when it switches between light and dark.
    const query = window.matchMedia('(prefers-color-scheme: dark)')
    const follow = () => (document.documentElement.dataset.theme = resolve('SYSTEM'))
    query.addEventListener?.('change', follow)
    return () => query.removeEventListener?.('change', follow)
  }, [theme])
  return <ThemeContext.Provider value={{ theme, setTheme }}>{children}</ThemeContext.Provider>
}
