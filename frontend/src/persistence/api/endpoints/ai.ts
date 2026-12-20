import type { Delivery, DeliverySummary, FixListing, FixSuggestion, ProviderCredentials, ProviderName, ProvidersOverview, Validation, ValidationState } from '../../../business/entities/ai'
import { api } from '../clients/http'

export const providersApi = {
  async list(): Promise<ProvidersOverview> {
    return (await api.get<ProvidersOverview>('/me/llm-providers')).data
  },
  async save(provider: ProviderName, credentials: ProviderCredentials): Promise<ProvidersOverview> {
    return (await api.put<ProvidersOverview>(`/me/llm-providers/${provider}`, credentials)).data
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
