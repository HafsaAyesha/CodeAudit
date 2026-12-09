import axios, { AxiosError } from 'axios'
import type { ApiErrorDetail } from '../../../business/entities/errors'
import { API_BASE_URL } from '../../configuration/api'

/** Shared Axios instance. Requests go to the same origin under /api with the session cookie. */
export const api = axios.create({
  baseURL: API_BASE_URL,
  withCredentials: true,
  headers: { 'Content-Type': 'application/json' },
})

export function errorDetail(err: unknown): ApiErrorDetail {
  if (err instanceof AxiosError) {
    const detail = err.response?.data?.detail
    if (detail && typeof detail === 'object' && 'message' in detail) return detail as ApiErrorDetail
    if (!err.response) return { code: 'network', message: 'Cannot reach CodeAudit. Check your connection.' }
  }
  return { code: 'unknown', message: 'Something went wrong. Please try again.' }
}

export const SESSION_EXPIRED_EVENT = 'codeaudit:session-expired'

/** Subscribe to "the session ended" (a 401 on a protected call); returns the unsubscribe. */
export function onSessionExpired(listener: (expired: boolean) => void): () => void {
  const handler = (e: Event) => listener(!!(e as CustomEvent<{ expired: boolean }>).detail?.expired)
  window.addEventListener(SESSION_EXPIRED_EVENT, handler)
  return () => window.removeEventListener(SESSION_EXPIRED_EVENT, handler)
}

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
