import type { Severity } from './auth'

export type ProviderName = 'GEMINI' | 'OPENAI' | 'ANTHROPIC' | 'LOCAL'
export type KeyStatus = 'NOT_CONFIGURED' | 'VERIFIED' | 'INVALID'

export type Provider = {
  provider: ProviderName
  label: string
  model: string
  /** Local LLM only: the user's server address (null until saved). */
  base_url: string | null
  /** True for Local LLM, where the user enters the address and model. */
  user_configured: boolean
  status: KeyStatus
  key_last_four: string | null
  is_default: boolean
  verified_at: string | null
  status_reason: string | null
}

/** What a provider card saves: the key, plus the address and model for Local LLM. */
export type ProviderCredentials = { api_key: string; base_url?: string; model?: string }

export type ProvidersOverview = {
  providers: Provider[]
  default_provider: ProviderName | null
  notice: string
}

export type FixStatus = 'GENERATING' | 'READY' | 'REJECTED' | 'FAILED'
export type Verdict = 'PASSED' | 'VALIDATION_FAILED'

export type FixSuggestion = {
  id: number
  status: FixStatus
  provider: ProviderName
  provider_label: string
  model: string
  diff: string | null
  file: string
  explanation: string | null
  failure_reason: string | null
  failure_kind: 'KEY_INVALID' | 'QUOTA' | 'CANCELLED' | null
  approved: boolean
  delivered: boolean
  verdict: Verdict | null
  edit_range: { file: string; start_line: number; end_line: number } | null
  updated_at: string
  finding: {
    id: string
    rule_id: string
    rule_name: string
    severity: Severity
    category: string
    message: string
    file_path: string
    line_start: number | null
    line_end: number | null
    status: string
  }
}

export type FixListing = {
  scan_number: number | null
  scan_is_current: boolean
  items: FixSuggestion[]
}

export type ValidationStage = 'PREPARING' | 'APPLYING' | 'ANALYSING' | 'DONE'

export type NewFinding = { rule_id: string; rule_name: string; severity: Severity; file: string; line: number | null; message: string }

export type ValidationFix = {
  fix_id: number
  rule_id: string | null
  rule_name: string | null
  file: string | null
  line: number | null
  verdict: Verdict | null
  verdict_reason: string | null
  target_resolved: boolean | null
  new_findings: NewFinding[]
  approved: boolean
  delivered: boolean
  fix_status: FixStatus | null
}

export type Validation = {
  id: number
  status: 'QUEUED' | 'RUNNING' | 'COMPLETED' | 'FAILED'
  current_stage: ValidationStage | null
  failure_reason: string | null
  queued_at: string
  finished_at: string | null
  fixes: ValidationFix[]
}

export type DeliverySummary = {
  type: 'PULL_REQUEST' | 'PATCH'
  scan_number: number
  revision: string | null
  fix_ids: number[]
  files: { file: string; added: number; removed: number }[]
  branch_name?: string
  target_branch?: string | null
  pr_title?: string
  file_name?: string
}

export type Delivery = {
  id: number
  type: 'PULL_REQUEST' | 'PATCH'
  branch_name: string | null
  pr_title: string | null
  pr_number: number | null
  pr_url: string | null
  created_at: string
  fix_ids: number[]
}

export type ValidationState = {
  validation: Validation | null
  delivery_summary: DeliverySummary | null
  last_delivery: Delivery | null
}
