import type { Severity } from './auth'
import type { Analyser } from './projects'

export type ScanStatus = 'QUEUED' | 'RUNNING' | 'COMPLETED' | 'COMPLETED_WITH_WARNINGS' | 'FAILED'
export type ScanStage = 'PREPARING_SNAPSHOT' | 'INDEXING' | 'ANALYSING' | 'AGGREGATING'
export type RunStatus = 'NOT_RUN' | 'RUNNING' | 'DONE' | 'FAILED'

export type ScanWarning = { type: string; message: string; file?: string; analyser?: string }

export type ScanSummary = {
  reported: number
  open: number
  by_severity: Record<Severity, number>
  by_analyser: Partial<Record<Analyser, number>>
  new: number
  reopened: number
  fixed: number
  parsed_files: number
  unparsable_files: number
  pr_comments_posted?: number
}

export type Scan = {
  id: number
  diff: { mode: 'PULL_REQUEST' | 'REVISIONS'; base_ref: string; head_ref: string; pr_title: string | null; pr_comments: boolean } | null
  scan_number: number
  scan_type: 'FULL' | 'DIFF_AWARE'
  diff_mode: 'PULL_REQUEST' | 'REVISIONS' | null
  pr_number: number | null
  base_revision: string | null
  head_revision: string | null
  source_context: string
  selected_analysers: Analyser[]
  status: ScanStatus
  current_stage: ScanStage | null
  failure_reason: string | null
  warnings: ScanWarning[]
  changed_file_count: number | null
  summary: ScanSummary | null
  queued_at: string
  started_at: string | null
  finished_at: string | null
  analyser_runs: { analyser: Analyser; status: RunStatus; duration_ms: number | null; error_message: string | null }[]
}

export type ScanOptions = {
  analysers: { id: Analyser; name: string; enabled: boolean; available: boolean; unavailable_reason: string | null }[]
  diff_aware_supported: boolean
  pr_comments_enabled: boolean
  has_layers: boolean
  active_scan: boolean
}

export type StartScan =
  | { scan_type: 'FULL'; analysers: Analyser[] }
  | { scan_type: 'DIFF_AWARE'; analysers: Analyser[]; diff_mode: 'PULL_REQUEST'; pr_number: number }
  | { scan_type: 'DIFF_AWARE'; analysers: Analyser[]; diff_mode: 'REVISIONS'; base: string; head: string }

export type PullRequest = {
  number: number
  title: string
  author: string | null
  head_ref: string
  base_ref: string
  updated_at: string | null
}

export type HistoryFilter = { scan_type?: 'FULL' | 'DIFF_AWARE'; status?: ScanStatus }
