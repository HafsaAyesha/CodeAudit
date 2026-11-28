import type { AxiosProgressEvent } from 'axios'
import { api } from './client'

export type Permission = { name: string; access: string; reason: string | null }

export type GitHubConnection = {
  configured: boolean
  connected: boolean
  status: 'CONNECTED' | 'INVALID' | null
  account_login: string | null
  account_type: 'USER' | 'ORGANIZATION' | null
  repository_count: number | null
  connected_at: string | null
  last_refreshed_at: string | null
  manage_url: string | null
  permissions: Permission[]
}

export type GitHubRepo = {
  id: number
  full_name: string
  name: string
  private: boolean
  default_branch: string
  updated_at: string | null
}

export type RepoVersion = {
  version_number: number
  archive_size_bytes: number
  extracted_size_bytes: number
  python_file_count: number
  uploaded_at: string
}

export type LocalRepo = {
  id: number
  name: string
  latest_version: number
  created_at: string
  linked_project: string | null
  current: RepoVersion
  versions: RepoVersion[]
}

export const githubApi = {
  connection: () => api.get<GitHubConnection>('/github/connection').then((r) => r.data),
  connect: () => api.post<{ url: string }>('/github/connect').then((r) => r.data.url),
  repositories: () =>
    api
      .get<{ repositories: GitHubRepo[]; last_refreshed_at: string }>('/github/repositories')
      .then((r) => r.data),
  branches: (fullName: string) =>
    api.get<{ branches: string[] }>(`/github/repositories/${fullName}/branches`).then((r) => r.data.branches),
  revoke: () => api.delete('/github/connection'),
}

type Progress = (fraction: number) => void
const onProgress = (cb?: Progress) => (e: AxiosProgressEvent) => cb?.(e.total ? e.loaded / e.total : 0)

export const localReposApi = {
  list: () => api.get<LocalRepo[]>('/local-repositories').then((r) => r.data),
  upload: (name: string, file: File, progress?: Progress) => {
    const form = new FormData()
    form.append('name', name)
    form.append('file', file)
    return api
      .post<LocalRepo>('/local-repositories', form, {
        headers: { 'Content-Type': 'multipart/form-data' },
        onUploadProgress: onProgress(progress),
      })
      .then((r) => r.data)
  },
  uploadVersion: (id: number, file: File, progress?: Progress) => {
    const form = new FormData()
    form.append('file', file)
    return api
      .post<LocalRepo>(`/local-repositories/${id}/versions`, form, {
        headers: { 'Content-Type': 'multipart/form-data' },
        onUploadProgress: onProgress(progress),
      })
      .then((r) => r.data)
  },
  remove: (id: number) => api.delete(`/local-repositories/${id}`),
}
