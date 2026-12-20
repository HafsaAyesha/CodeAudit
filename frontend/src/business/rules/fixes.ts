import type { FixSuggestion } from '../entities/ai'

export const MAX_FIXES_PER_REQUEST = 10

/** E9.7: two fixes that change overlapping lines of one file cannot be selected together. */
export function fixesOverlap(a: FixSuggestion, b: FixSuggestion): boolean {
  const x = a.edit_range
  const y = b.edit_range
  return !!x && !!y && x.file === y.file && x.start_line <= y.end_line && y.start_line <= x.end_line
}
