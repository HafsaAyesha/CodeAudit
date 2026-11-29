import { api } from './client'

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

export const authApi = {
  register: (body: { full_name: string; email: string; password: string; confirm_password: string }) =>
    api.post<User>('/auth/register', body).then((r) => r.data),
  login: (body: { email: string; password: string }) => api.post<User>('/auth/login', body).then((r) => r.data),
  logout: () => api.post('/auth/logout'),
  forgotPassword: (email: string) =>
    api.post<{ message: string }>('/auth/forgot-password', { email }).then((r) => r.data),
  checkResetToken: (token: string) => api.get(`/auth/reset-password/${encodeURIComponent(token)}`),
  resetPassword: (body: { token: string; password: string; confirm_password: string }) =>
    api.post<{ message: string }>('/auth/reset-password', body).then((r) => r.data),
}

export const meApi = {
  get: () => api.get<User>('/me').then((r) => r.data),
  updateProfile: (body: { full_name: string; email: string; current_password?: string }) =>
    api.put<User>('/me', body).then((r) => r.data),
  changePassword: (body: { current_password: string; new_password: string; confirm_password: string }) =>
    api.post('/me/password', body),
  updateSettings: (body: { theme: Theme; default_findings_filters: FindingsFilters }) =>
    api.put<User>('/me/settings', body).then((r) => r.data),
  runningJobs: () => api.get<{ running: boolean }>('/me/running-jobs').then((r) => r.data),
  deleteAccount: (password: string) => api.post('/me/delete', { password }),
}
