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
  /** Name of the user's project for this repository, if any (MK3.2 "In project"). */
  project: string | null
}

export type RepoVersion = {
  version_number: number
  archive_size_bytes: number
  extracted_size_bytes: number
  python_file_count: number
  uploaded_at: string
  /** FR3.20: scans that used this version. */
  scan_numbers: number[]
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

/** Files above this are sent in parts: Vercel Functions accept request bodies up to 4.5 MB. */
export const SINGLE_UPLOAD_BYTES = 4 * 1024 * 1024
const MULTIPART = { 'Content-Type': 'multipart/form-data' }

/** Send a file in parts and return the upload id the create/version calls accept. */
async function uploadInParts(file: File, progress?: Progress): Promise<string> {
  const { upload_id, part_bytes } = (
    await api.post<{ upload_id: string; part_bytes: number }>('/uploads', {
      filename: file.name,
      size_bytes: file.size,
    })
  ).data
  for (let start = 0, n = 0; start < file.size; start += part_bytes, n++) {
    const part = file.slice(start, start + part_bytes)
    await api.put(`/uploads/${upload_id}/parts/${n}`, part, {
      headers: { 'Content-Type': 'application/octet-stream' },
      onUploadProgress: (e) => progress?.((start + (e.loaded ?? 0)) / file.size),
    })
  }
  progress?.(1)
  return upload_id
}

export const localReposApi = {
  list: () => api.get<LocalRepo[]>('/local-repositories').then((r) => r.data),
  upload: async (name: string, file: File, progress?: Progress) => {
    const form = new FormData()
    form.append('name', name)
    if (file.size > SINGLE_UPLOAD_BYTES) {
      form.append('upload_id', await uploadInParts(file, progress))
      return api.post<LocalRepo>('/local-repositories', form, { headers: MULTIPART }).then((r) => r.data)
    }
    form.append('file', file)
    return api
      .post<LocalRepo>('/local-repositories', form, {
        headers: { 'Content-Type': 'multipart/form-data' },
        onUploadProgress: onProgress(progress),
      })
      .then((r) => r.data)
  },
  uploadVersion: async (id: number, file: File, progress?: Progress) => {
    const form = new FormData()
    if (file.size > SINGLE_UPLOAD_BYTES) {
      form.append('upload_id', await uploadInParts(file, progress))
      return api
        .post<LocalRepo>(`/local-repositories/${id}/versions`, form, { headers: MULTIPART })
        .then((r) => r.data)
    }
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
