export type Theme = 'LIGHT' | 'DARK' | 'SYSTEM'
export type Severity = 'CRITICAL' | 'HIGH' | 'MEDIUM' | 'LOW'
export type FindingStatus = 'OPEN' | 'IGNORED' | 'FIXED'
export type FindingsFilters = { severity: Severity[]; status: FindingStatus[] }

export type User = {
  id: number
  full_name: string
  email: string
  theme: Theme
  default_findings_filters: FindingsFilters | null
}
