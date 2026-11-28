import type { Severity } from './auth'
import { api } from './client'

export type ProviderName = 'GEMINI' | 'OPENAI' | 'ANTHROPIC'
export type KeyStatus = 'NOT_CONFIGURED' | 'VERIFIED' | 'INVALID'

export type Provider = {
  provider: ProviderName
  label: string
  model: string
  status: KeyStatus
  key_last_four: string | null
  is_default: boolean
  verified_at: string | null
  status_reason: string | null
}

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

export const MAX_FIXES_PER_REQUEST = 10

export const providersApi = {
  async list(): Promise<ProvidersOverview> {
    return (await api.get<ProvidersOverview>('/me/llm-providers')).data
  },
  async save(provider: ProviderName, apiKey: string): Promise<ProvidersOverview> {
    return (await api.put<ProvidersOverview>(`/me/llm-providers/${provider}`, { api_key: apiKey })).data
  },
  async remove(provider: ProviderName): Promise<ProvidersOverview> {
    return (await api.delete<ProvidersOverview>(`/me/llm-providers/${provider}`)).data
  },
  async setDefault(provider: ProviderName): Promise<ProvidersOverview> {
    return (await api.put<ProvidersOverview>('/me/llm-providers/default', { provider })).data
  },
}

export const fixesApi = {
  async list(projectId: number): Promise<FixListing> {
    return (await api.get<FixListing>(`/projects/${projectId}/fixes`)).data
  },
  async request(projectId: number, findingIds: string[], provider?: ProviderName): Promise<FixListing> {
    return (await api.post<FixListing>(`/projects/${projectId}/fixes`, { finding_ids: findingIds, provider })).data
  },
  async regenerate(projectId: number, id: number): Promise<FixSuggestion> {
    return (await api.post<FixSuggestion>(`/projects/${projectId}/fixes/${id}/regenerate`)).data
  },
  async reject(projectId: number, id: number): Promise<FixSuggestion> {
    return (await api.post<FixSuggestion>(`/projects/${projectId}/fixes/${id}/reject`)).data
  },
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

/** E9.7: two fixes that change overlapping lines of one file cannot be selected together. */
export function fixesOverlap(a: FixSuggestion, b: FixSuggestion): boolean {
  const x = a.edit_range
  const y = b.edit_range
  return !!x && !!y && x.file === y.file && x.start_line <= y.end_line && y.start_line <= x.end_line
}

export const validationsApi = {
  async start(projectId: number, fixIds: number[]): Promise<Validation> {
    return (await api.post<Validation>(`/projects/${projectId}/validations`, { fix_ids: fixIds })).data
  },
  async latest(projectId: number): Promise<ValidationState> {
    return (await api.get<ValidationState>(`/projects/${projectId}/validations/latest`)).data
  },
  async approve(projectId: number, validationId: number, fixIds: number[]) {
    return (
      await api.post<{ validation: Validation; delivery_summary: DeliverySummary }>(
        `/projects/${projectId}/validations/${validationId}/approve`,
        { fix_ids: fixIds },
      )
    ).data
  },
  async branchExists(projectId: number, name: string): Promise<boolean> {
    return (await api.get<{ exists: boolean }>(`/projects/${projectId}/branch-exists`, { params: { name } })).data.exists
  },
  async createPullRequest(projectId: number, branchName: string, prTitle: string): Promise<Delivery> {
    return (
      await api.post<Delivery>(`/projects/${projectId}/deliveries`, {
        type: 'PULL_REQUEST',
        branch_name: branchName,
        pr_title: prTitle,
      })
    ).data
  },
  async createPatch(projectId: number): Promise<Delivery> {
    return (await api.post<Delivery>(`/projects/${projectId}/deliveries`, { type: 'PATCH' })).data
  },
  async downloadPatch(projectId: number, deliveryId: number): Promise<{ blob: Blob; name: string }> {
    const r = await api.get<Blob>(`/projects/${projectId}/deliveries/${deliveryId}/patch`, { responseType: 'blob' })
    const disposition = String(r.headers['content-disposition'] ?? '')
    const name = /filename="([^"]+)"/.exec(disposition)?.[1] ?? 'codeaudit-fixes.patch'
    return { blob: r.data, name }
  },
}
