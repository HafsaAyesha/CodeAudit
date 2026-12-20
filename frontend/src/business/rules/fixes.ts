import type { FixSuggestion } from '../entities/ai'

export const MAX_FIXES_PER_REQUEST = 10

export const AI_FIXES_UNAVAILABLE = 'AI fixes are not available in this version.'

/**
 * M4 (LLM-Assisted Fix and Validation) is hidden while the release shows M1, M5, M6 and M8 only.
 * The implementation stays in place. Build with VITE_AI_FIXES_ENABLED=true to show it again.
 */
export function aiFixesEnabled(): boolean {
  return import.meta.env.VITE_AI_FIXES_ENABLED === 'true'
}

/** E9.7: two fixes that change overlapping lines of one file cannot be selected together. */
export function fixesOverlap(a: FixSuggestion, b: FixSuggestion): boolean {
  const x = a.edit_range
  const y = b.edit_range
  return !!x && !!y && x.file === y.file && x.start_line <= y.end_line && y.start_line <= x.end_line
}
