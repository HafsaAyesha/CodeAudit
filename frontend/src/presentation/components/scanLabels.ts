import type { Analyser } from '../../business/entities/projects'
import type { RunStatus, Scan, ScanStatus } from '../../business/entities/scans'

export const ANALYSER_SHORT: Record<Analyser, string> = {
  STATIC: 'STATIC',
  ML: 'ML',
  ARCHITECTURE: 'ARCH',
  SE_STANDARDS: 'SE',
}

/** The analysers the UI offers and shows while it is scoped to M1, M5, M6 and M8. */
export const VISIBLE_ANALYSERS: readonly Analyser[] = ['STATIC']

export const isVisibleAnalyser = (a: Analyser) => VISIBLE_ANALYSERS.includes(a)

export const ANALYSER_NAME: Record<Analyser, string> = {
  STATIC: 'Static Analysis',
  ML: 'ML Classifier',
  ARCHITECTURE: 'Architecture Conformance',
  SE_STANDARDS: 'SE Standards',
}

export const STATUS_LABEL: Record<ScanStatus, string> = {
  QUEUED: 'Queued',
  RUNNING: 'Running',
  COMPLETED: 'Completed',
  COMPLETED_WITH_WARNINGS: 'Completed with warnings',
  FAILED: 'Failed',
}

export const STATUS_CLASS: Record<ScanStatus, string> = {
  QUEUED: 's-q',
  RUNNING: 's-run',
  COMPLETED: 's-ok',
  COMPLETED_WITH_WARNINGS: 's-warn',
  FAILED: 's-fail',
}

export const RUN_LABEL: Record<RunStatus, [string, string]> = {
  NOT_RUN: ['Waiting', 's-q'],
  RUNNING: ['Running', 's-run'],
  DONE: ['Done', 's-ok'],
  FAILED: ['Failed', 's-fail'],
}

/** "3m 41s" */
export function formatDuration(ms: number) {
  const total = Math.max(0, Math.round(ms / 1000))
  const m = Math.floor(total / 60)
  const s = total % 60
  return `${m}m ${String(s).padStart(2, '0')}s`
}

export function scanDuration(scan: Scan, now = Date.now()) {
  if (!scan.started_at) return null
  const end = scan.finished_at ? new Date(scan.finished_at).getTime() : now
  return formatDuration(end - new Date(scan.started_at).getTime())
}

export function formatDateTime(iso: string) {
  return new Date(iso).toLocaleString(undefined, {
    day: 'numeric',
    month: 'short',
    year: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  })
}

/** What was scanned: a short commit for GitHub, the uploaded version for local projects. */
export function revisionLabel(scan: Scan) {
  const rev = scan.head_revision
  if (!rev) return '–'
  return /^[0-9a-f]{40}$/.test(rev) ? rev.slice(0, 7) : rev
}

export const scanTypeLabel = (scan: Scan) => (scan.scan_type === 'FULL' ? 'Full' : 'Diff-aware')
