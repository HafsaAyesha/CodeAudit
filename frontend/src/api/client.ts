import axios from 'axios'

/** Shared Axios instance. Requests go to the same origin under /api with the session cookie. */
export const api = axios.create({
  baseURL: '/api',
  withCredentials: true,
  headers: { 'Content-Type': 'application/json' },
})

export type Health = { status: string }

export async function getHealth(): Promise<Health> {
  const { data } = await api.get<Health>('/health')
  return data
}
