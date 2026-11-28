import { useEffect, useState, type ReactNode } from 'react'
import { ThemeContext, type Theme } from './theme'

function resolve(theme: Theme): 'light' | 'dark' {
  if (theme !== 'SYSTEM') return theme === 'DARK' ? 'dark' : 'light'
  return window.matchMedia?.('(prefers-color-scheme: dark)').matches ? 'dark' : 'light'
}

export function ThemeProvider({ children }: { children: ReactNode }) {
  const [theme, setTheme] = useState<Theme>(
    () => (localStorage.getItem('codeaudit.theme') as Theme | null) ?? 'LIGHT',
  )
  useEffect(() => {
    document.documentElement.dataset.theme = resolve(theme)
    localStorage.setItem('codeaudit.theme', theme)
  }, [theme])
  return <ThemeContext.Provider value={{ theme, setTheme }}>{children}</ThemeContext.Provider>
}
