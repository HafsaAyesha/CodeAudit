// Module 6 frontend integration (new): the Local Repositories tab, the repositories service and
// the real upload endpoint working together, with only the HTTP client mocked. A small archive
// goes in one multipart request; a large one goes through the parts API (Vercel's 4.5 MB request
// limit) before the repository is named. The server's rejection reason reaches the screen.
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { AxiosError, AxiosHeaders } from 'axios'
import { MemoryRouter } from 'react-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import type { LocalRepo, RepoVersion } from '../../../src/business/entities/repositories'
import { api } from '../../../src/persistence/api/clients/http'
import { SINGLE_UPLOAD_BYTES } from '../../../src/persistence/api/endpoints/repositories'
import LocalReposTab from '../../../src/presentation/pages/settings/LocalReposTab'

vi.mock('../../../src/persistence/api/clients/http', async (orig) => ({
  ...(await orig<typeof import('../../../src/persistence/api/clients/http')>()),
  api: { get: vi.fn(), post: vi.fn(), put: vi.fn(), delete: vi.fn() },
}))

const v1: RepoVersion = {
  version_number: 1, archive_size_bytes: 1_000, extracted_size_bytes: 3_000, python_file_count: 3,
  uploaded_at: '2026-10-01T10:00:00Z', scan_numbers: [],
}
const uploaded: LocalRepo = {
  id: 1, name: 'legacy-billing', latest_version: 1, created_at: '2026-10-01T10:00:00Z', linked_project: null,
  current: v1, versions: [v1],
}

function apiError(status: number, detail: object) {
  const headers = new AxiosHeaders()
  return new AxiosError('err', String(status), { headers }, null, {
    status, statusText: '', headers: {}, config: { headers }, data: { detail },
  })
}

function renderTab() {
  return render(<MemoryRouter><LocalReposTab /></MemoryRouter>)
}

beforeEach(() => {
  vi.resetAllMocks()
  vi.mocked(api.get).mockResolvedValue({ data: [] })
  vi.mocked(api.put).mockResolvedValue({ data: null })
})

describe('local repository upload through the real endpoint', () => {
  it('loads the list from the API on opening the tab', async () => {
    renderTab()
    await screen.findByTestId('zip-input')
    expect(api.get).toHaveBeenCalledWith('/local-repositories')
  })

  it('uploads a small archive in one request and lists the new repository', async () => {
    vi.mocked(api.post).mockResolvedValue({ data: uploaded })
    renderTab()
    const user = userEvent.setup()
    await user.upload(await screen.findByTestId('zip-input'), new File(['PK'], 'legacy-billing.zip', { type: 'application/zip' }))
    await user.click(screen.getByRole('button', { name: 'Upload' }))

    expect(await screen.findByText('Repository uploaded.')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /legacy-billing/ })).toBeInTheDocument()
    expect(api.post).toHaveBeenCalledTimes(1)
    const [url, form] = vi.mocked(api.post).mock.calls[0]
    expect(url).toBe('/local-repositories')
    expect((form as FormData).get('name')).toBe('legacy-billing')
    expect((form as FormData).get('file')).toBeInstanceOf(File)
    expect(api.put).not.toHaveBeenCalled()
  })

  it('uploads a large archive in parts, then names the upload', async () => {
    vi.mocked(api.post)
      .mockResolvedValueOnce({ data: { upload_id: 'u1', part_bytes: SINGLE_UPLOAD_BYTES } })
      .mockResolvedValueOnce({ data: uploaded })
    renderTab()
    const user = userEvent.setup()
    const big = new File([new Uint8Array(SINGLE_UPLOAD_BYTES + 5)], 'legacy-billing.zip', { type: 'application/zip' })
    await user.upload(await screen.findByTestId('zip-input'), big)
    await user.click(screen.getByRole('button', { name: 'Upload' }))

    expect(await screen.findByText('Repository uploaded.')).toBeInTheDocument()
    expect(vi.mocked(api.post).mock.calls[0]).toEqual(['/uploads', { filename: 'legacy-billing.zip', size_bytes: big.size }])
    expect(vi.mocked(api.put).mock.calls.map((c) => c[0])).toEqual(['/uploads/u1/parts/0', '/uploads/u1/parts/1'])
    const [url, form] = vi.mocked(api.post).mock.calls[1]
    expect(url).toBe('/local-repositories')
    expect((form as FormData).get('upload_id')).toBe('u1')
    expect((form as FormData).get('file')).toBeNull()
  })

  // ATC-105
  it("shows the server's rejection reason and lists nothing", async () => {
    vi.mocked(api.post).mockRejectedValue(
      apiError(422, { code: 'archive_rejected', message: 'The archive contains no Python files.' }),
    )
    renderTab()
    const user = userEvent.setup()
    await user.upload(await screen.findByTestId('zip-input'), new File(['PK'], 'notes.zip', { type: 'application/zip' }))
    await user.click(screen.getByRole('button', { name: 'Upload' }))

    expect(await screen.findByText('The archive contains no Python files.')).toBeInTheDocument()
    expect(screen.queryByText('Repository uploaded.')).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /notes/ })).not.toBeInTheDocument()
  })
})
