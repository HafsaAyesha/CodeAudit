import { useEffect, useState, type ReactNode } from 'react'
import { ThemeContext, type Theme } from './theme'

export function ThemeProvider({ children }: { children: ReactNode }) {
  const [theme, setTheme] = useState<Theme>(
    () => (localStorage.getItem('codeaudit.theme') as Theme | null) ?? 'LIGHT',
  )
  useEffect(() => {
    document.documentElement.dataset.theme = theme.toLowerCase()
    localStorage.setItem('codeaudit.theme', theme)
  }, [theme])
  return <ThemeContext.Provider value={{ theme, setTheme }}>{children}</ThemeContext.Provider>
}
