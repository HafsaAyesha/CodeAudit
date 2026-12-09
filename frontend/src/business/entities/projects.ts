import type { Severity } from './auth'

export type Analyser = 'STATIC' | 'ML' | 'ARCHITECTURE' | 'SE_STANDARDS'

export type Project = {
  id: number
  name: string
  source_type: 'GITHUB' | 'LOCAL'
  github_repo_full_name: string | null
  branch: string | null
  local_repository_id: number | null
  local_repository_name: string | null
  local_version: number | null
  local_uploaded_at: string | null
  created_at: string
  updated_at: string
  last_scan: { scan_number: number; status: string; finished_at: string | null; queued_at: string } | null
  open_findings: Record<Severity, number>
  has_active_work: boolean
}

export type Rule = {
  id: string
  analyser: Analyser
  category: string
  name: string
  description: string
  severity: Severity
}

export type Catalogue = {
  analysers: { id: Analyser; name: string; rules: Rule[] }[]
  ml_confidence_threshold: number
  default_thresholds: Thresholds
  default_exclusions: string[]
}

export type DocTarget = 'MODULE' | 'CLASS' | 'PUBLIC_FUNCTION' | 'METHOD'

export type Thresholds = {
  max_function_lines: number
  max_class_lines: number
  max_module_lines: number
  max_nesting: number
  max_complexity: number
  min_duplicate_lines: number
  docstrings_required: DocTarget[]
}

export type Layer = { id?: number; name: string; description: string | null; paths: string[] }
export type RuleSetting = { enabled?: boolean; severity_override?: Severity | null }

export type ProjectSettings = {
  architecture: { layers: Layer[]; allowed: [string, string][] }
  enabled_analysers: Analyser[]
  rule_settings: Record<string, RuleSetting>
  thresholds: Thresholds
  exclusions: string[]
  pr_comments_enabled: boolean
  updated_at: string
}

export type ProjectCreate =
  | { name: string; source_type: 'GITHUB'; github_repo_full_name: string; branch: string }
  | { name: string; source_type: 'LOCAL'; local_repository_id: number }
