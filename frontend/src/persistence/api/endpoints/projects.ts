import type { Analyser, Catalogue, Layer, Project, ProjectCreate, ProjectSettings, RuleSetting, Thresholds } from '../../../business/entities/projects'
import { api } from '../clients/http'

type Saved = { message: string; settings: ProjectSettings }

export const projectsApi = {
  list: () => api.get<Project[]>('/projects').then((r) => r.data),
  get: (id: number) => api.get<Project>(`/projects/${id}`).then((r) => r.data),
  create: (body: ProjectCreate) => api.post<Project>('/projects', body).then((r) => r.data),
  update: (id: number, body: { name: string; branch?: string | null }) =>
    api.put<Project>(`/projects/${id}`, body).then((r) => r.data),
  remove: (id: number) => api.delete(`/projects/${id}`),
  folders: (id: number) => api.get<{ folders: string[] }>(`/projects/${id}/folders`).then((r) => r.data.folders),
  catalogue: () => api.get<Catalogue>('/analysis/rules').then((r) => r.data),
  settings: (id: number) => api.get<ProjectSettings>(`/projects/${id}/settings`).then((r) => r.data),
  saveArchitecture: (id: number, body: { layers: Layer[]; allowed: [string, string][] }) =>
    api.put<Saved>(`/projects/${id}/settings/architecture`, body).then((r) => r.data),
  saveRules: (id: number, body: { enabled_analysers: Analyser[]; rule_settings: Record<string, RuleSetting> }) =>
    api.put<Saved>(`/projects/${id}/settings/rules`, body).then((r) => r.data),
  saveThresholds: (id: number, body: Thresholds) =>
    api.put<Saved>(`/projects/${id}/settings/thresholds`, body).then((r) => r.data),
  saveExclusions: (id: number, body: { exclusions: string[]; pr_comments_enabled: boolean }) =>
    api.put<Saved>(`/projects/${id}/settings/exclusions`, body).then((r) => r.data),
}
