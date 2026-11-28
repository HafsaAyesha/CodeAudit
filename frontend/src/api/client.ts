import axios, { AxiosError } from 'axios'

/** Shared Axios instance. Requests go to the same origin under /api with the session cookie. */
export const api = axios.create({
  baseURL: '/api',
  withCredentials: true,
  headers: { 'Content-Type': 'application/json' },
})

/** Error body shape returned by the backend: {"detail": {code, message, fields?}}. */
export type ApiErrorDetail = {
  code: string
  message: string
  fields?: Record<string, string>
  [extra: string]: unknown
}

export function errorDetail(err: unknown): ApiErrorDetail {
  if (err instanceof AxiosError) {
    const detail = err.response?.data?.detail
    if (detail && typeof detail === 'object' && 'message' in detail) return detail as ApiErrorDetail
    if (!err.response) return { code: 'network', message: 'Cannot reach CodeAudit. Check your connection.' }
  }
  return { code: 'unknown', message: 'Something went wrong. Please try again.' }
}

export const SESSION_EXPIRED_EVENT = 'codeaudit:session-expired'

// Any 401 on a protected call means the session is gone; the auth provider listens for this
// and sends the user to Log In (E2.6, E2.7).
api.interceptors.response.use(
  (r) => r,
  (err: AxiosError<{ detail?: ApiErrorDetail }>) => {
    const url = err.config?.url ?? ''
    if (err.response?.status === 401 && !url.startsWith('/auth/')) {
      const code = err.response.data?.detail?.code
      window.dispatchEvent(new CustomEvent(SESSION_EXPIRED_EVENT, { detail: { expired: code === 'session_expired' } }))
    }
    return Promise.reject(err)
  },
)

export type Health = { status: string }

export async function getHealth(): Promise<Health> {
  const { data } = await api.get<Health>('/health')
  return data
}
