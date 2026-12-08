import type { Dashboard, ExportContent, FindingDetail, FindingFilters, FindingsPage } from '../../../business/entities/findings'
import { api } from '../clients/http'

// Axios sends arrays as severity[]=X; the API expects repeated keys (severity=X&severity=Y).
function params(obj: Record<string, unknown>) {
  const p = new URLSearchParams()
  for (const [k, v] of Object.entries(obj)) {
    if (v === undefined || v === null || v === '') continue
    if (Array.isArray(v)) v.forEach((x) => p.append(k, String(x)))
    else p.append(k, String(v))
  }
  return p
}

export const findingsApi = {
  dashboard: (projectId: number) => api.get<Dashboard>(`/projects/${projectId}/dashboard`).then((r) => r.data),
  list: (projectId: number, scan: number | undefined, filters: FindingFilters) =>
    api.get<FindingsPage>(`/projects/${projectId}/findings`, { params: params({ scan, ...filters }) }).then((r) => r.data),
  detail: (projectId: number, id: string, scan?: number) =>
    api.get<FindingDetail>(`/projects/${projectId}/findings/${id}`, { params: params({ scan }) }).then((r) => r.data),
  setStatus: (projectId: number, ids: string[], status: 'IGNORED' | 'OPEN') =>
    api
      .post<{ message: string }>(`/projects/${projectId}/findings/status`, { finding_ids: ids, status })
      .then((r) => r.data),
  export: async (projectId: number, content: ExportContent, format: 'csv' | 'json', scan: number, filters: FindingFilters) => {
    let r
    try {
      r = await api.get<Blob>(`/projects/${projectId}/exports`, {
        params: params({ content, format, scan, ...(content === 'findings' ? filters : {}) }),
        responseType: 'blob',
      })
    } catch (err) {
      // Errors arrive as a Blob too; turn the body back into JSON so errorDetail() can read it.
      const res = (err as { response?: { data?: unknown } }).response
      if (res && res.data instanceof Blob) {
        try {
          res.data = JSON.parse(await res.data.text())
        } catch {
          /* leave it */
        }
      }
      throw err
    }
    const disposition = String(r.headers['content-disposition'] ?? '')
    const name = /filename="([^"]+)"/.exec(disposition)?.[1] ?? `codeaudit-${content}.${format}`
    return { blob: r.data, name }
  },
}
