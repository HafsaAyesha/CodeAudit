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
