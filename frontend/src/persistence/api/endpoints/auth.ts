import type { FindingsFilters, Theme, User } from '../../../business/entities/auth'
import { api } from '../clients/http'

export const authApi = {
  register: (body: { full_name: string; email: string; password: string; confirm_password: string }) =>
    api.post<User>('/auth/register', body).then((r) => r.data),
  login: (body: { email: string; password: string }) => api.post<User>('/auth/login', body).then((r) => r.data),
  logout: () => api.post('/auth/logout'),
  verifyEmail: (body: { email: string; code: string }) =>
    api.post<{ message: string }>('/auth/verify-email', body).then((r) => r.data),
  resendVerification: (email: string) =>
    api.post<{ message: string }>('/auth/resend-verification', { email }).then((r) => r.data),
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
