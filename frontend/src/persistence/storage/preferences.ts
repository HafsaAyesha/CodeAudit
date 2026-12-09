import type { Theme } from '../../business/entities/auth'

const THEME_KEY = 'codeaudit.theme'

/** The theme last used in this browser, so the first paint matches before the profile loads. */
export function loadTheme(): Theme | null {
  return localStorage.getItem(THEME_KEY) as Theme | null
}

export function saveTheme(theme: Theme): void {
  localStorage.setItem(THEME_KEY, theme)
}
