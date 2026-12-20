import type { HistoryFilter, PullRequest, Scan, ScanOptions, StartScan } from '../../../business/entities/scans'
import { api } from '../clients/http'

export const scansApi = {
  options: (projectId: number) => api.get<ScanOptions>(`/projects/${projectId}/scan-options`).then((r) => r.data),
  start: (projectId: number, body: StartScan) => api.post<Scan>(`/projects/${projectId}/scans`, body).then((r) => r.data),
  pullRequests: (projectId: number) =>
    api.get<PullRequest[]>(`/projects/${projectId}/pull-requests`).then((r) => r.data),
  /** Where the server has no scan worker, runs a queued scan; resolves when it has ended. */
  run: (projectId: number, scanNumber: number) =>
    api.post<Scan>(`/projects/${projectId}/scans/${scanNumber}/run`, undefined, { timeout: 0 }).then((r) => r.data),
  current: (projectId: number) => api.get<Scan | null>(`/projects/${projectId}/scans/current`).then((r) => r.data),
  history: (projectId: number, filter: HistoryFilter = {}) =>
    api.get<Scan[]>(`/projects/${projectId}/scans`, { params: filter }).then((r) => r.data),
}
