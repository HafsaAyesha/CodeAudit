import type { FindingStatus, Severity } from './auth'
import { api } from './client'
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

export function downloadBlob(blob: Blob, name: string) {
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = name
  document.body.appendChild(a)
  a.click()
  a.remove()
  URL.revokeObjectURL(url)
}
