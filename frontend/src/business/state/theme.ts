import { createContext, useContext } from 'react'

export type Theme = 'LIGHT' | 'DARK' | 'SYSTEM'

type ThemeState = { theme: Theme; setTheme: (t: Theme) => void }

export const ThemeContext = createContext<ThemeState>({ theme: 'LIGHT', setTheme: () => {} })

export const useTheme = () => useContext(ThemeContext)
