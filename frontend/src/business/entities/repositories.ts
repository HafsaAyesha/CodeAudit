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
