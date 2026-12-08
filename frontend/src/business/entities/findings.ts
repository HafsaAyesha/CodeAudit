import type { FindingStatus, Severity } from './auth'
import type { Analyser } from './projects'
import type { Scan } from './scans'

export type Finding = {
  id: string
  rule_id: string
  rule_name: string
  category: string
  severity: Severity
  file_path: string
  line_start: number | null
  line_end: number | null
  message: string
  analysers: Analyser[]
  status: FindingStatus
  confidence: number | null
  first_scan_number: number | null
  fixed_in_scan_number: number | null
}

export type FindingDetail = Finding & {
  rule_description: string | null
  default_severity: Severity | null
  evidence: Record<string, unknown> & { snippet?: { start_line: number; code: string } }
  last_scan_number: number | null
}

export type SortKey = 'severity' | 'category' | 'rule' | 'file' | 'source' | 'status' | 'confidence'

export type FindingFilters = {
  severity?: Severity[]
  category?: string[]
  file?: string
  analyser?: Analyser[]
  status?: FindingStatus[]
  sort?: SortKey
  order?: 'asc' | 'desc'
}

export type FindingsPage = {
  scan: Scan
  is_latest: boolean
  scans: { scan_number: number; scan_type: string; head_revision: string | null; finished_at: string | null }[]
  total: number
  count: number
  facets: { categories: string[]; files: string[]; analysers: Analyser[] }
  architecture_ran: boolean
  items: Finding[]
}

export type Dashboard = {
  latest_scan: Scan | null
  latest_completed_scan_number: number | null
  open_by_severity: Record<Severity, number>
  open_by_analyser: Record<Analyser, number>
  changes: {
    scan_number: number
    compared_with: { scan_number: number; scan_type: string } | null
    new: number
    fixed: number
  } | null
  recent_scans: Scan[]
  active_scan: Scan | null
}

export type ExportContent = 'findings' | 'quality' | 'architecture' | 'summary'
