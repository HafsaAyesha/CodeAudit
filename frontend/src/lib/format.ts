/** Up to two initials for the avatar circle, e.g. "Sara Ahmed" -> "SA". */
export function initials(name: string) {
  return name
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((p) => p[0]!.toUpperCase())
    .join('')
}

export function formatBytes(bytes: number) {
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`
}

export function formatDate(iso: string) {
  // Day first, as every mockup shows it ("21 Oct 2026").
  return new Date(iso).toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric' })
}

/** "2 hours ago", "Yesterday", "3 days ago"… */
export function timeAgo(iso: string, now = Date.now()) {
  const s = Math.max(0, Math.round((now - new Date(iso).getTime()) / 1000))
  if (s < 60) return 'just now'
  const m = Math.round(s / 60)
  if (m < 60) return `${m} min ago`
  const h = Math.round(m / 60)
  if (h < 24) return `${h} hour${h === 1 ? '' : 's'} ago`
  const d = Math.round(h / 24)
  if (d === 1) return 'Yesterday'
  if (d < 7) return `${d} days ago`
  const w = Math.round(d / 7)
  if (d < 30) return `${w} week${w === 1 ? '' : 's'} ago`
  return formatDate(iso)
}

export const MAX_UPLOAD_BYTES = 50 * 1024 * 1024

/** FR3.20 "Used by": "Scans #5–#6" for a run of numbers, "Scans #1, #3" otherwise. */
export function usedBy(numbers: number[]): string {
  if (numbers.length === 0) return 'No scans'
  if (numbers.length === 1) return `Scan #${numbers[0]}`
  const contiguous = numbers.every((n, i) => i === 0 || n === numbers[i - 1] + 1)
  if (contiguous) return `Scans #${numbers[0]}–#${numbers[numbers.length - 1]}`
  return `Scans ${numbers.map((n) => `#${n}`).join(', ')}`
}
