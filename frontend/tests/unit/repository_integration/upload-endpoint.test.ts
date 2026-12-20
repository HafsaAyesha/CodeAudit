// Module 6 unit tests: the upload endpoint sends small archives whole and large ones in parts.
// Moved from src/persistence/api/endpoints/repositories.test.ts.
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { api } from '../../../src/persistence/api/clients/http'
import { localReposApi, SINGLE_UPLOAD_BYTES } from '../../../src/persistence/api/endpoints/repositories'

vi.mock('../../../src/persistence/api/clients/http', () => ({ api: { post: vi.fn(), put: vi.fn(), get: vi.fn(), delete: vi.fn() } }))

const repo = { id: 3, name: 'big' }

describe('local repository uploads', () => {
  beforeEach(() => {
    vi.mocked(api.post).mockReset()
    vi.mocked(api.put).mockReset().mockResolvedValue({ data: null })
  })

  it('sends a small archive in one request', async () => {
    vi.mocked(api.post).mockResolvedValue({ data: repo })
    const file = new File(['x'], 'r.zip')
    await localReposApi.upload('small', file)
    const [url, form] = vi.mocked(api.post).mock.calls[0]
    expect(url).toBe('/local-repositories')
    expect((form as FormData).get('file')).toBeInstanceOf(File)
    expect(api.put).not.toHaveBeenCalled()
  })

  it('sends a large archive in parts, then names the upload (Vercel 4.5 MB limit)', async () => {
    vi.mocked(api.post)
      .mockResolvedValueOnce({ data: { upload_id: 'u1', part_bytes: SINGLE_UPLOAD_BYTES } })
      .mockResolvedValueOnce({ data: repo })
    const file = new File([new Uint8Array(SINGLE_UPLOAD_BYTES * 2 + 10)], 'r.zip')
    const progress = vi.fn()
    expect(await localReposApi.uploadVersion(3, file, progress)).toEqual(repo)

    expect(vi.mocked(api.post).mock.calls[0]).toEqual([
      '/uploads',
      { filename: 'r.zip', size_bytes: file.size },
    ])
    expect(vi.mocked(api.put).mock.calls.map((c) => c[0])).toEqual([
      '/uploads/u1/parts/0',
      '/uploads/u1/parts/1',
      '/uploads/u1/parts/2',
    ])
    expect((vi.mocked(api.put).mock.calls[2][1] as Blob).size).toBe(10)
    const [url, form, config] = vi.mocked(api.post).mock.calls[1]
    expect(url).toBe('/local-repositories/3/versions')
    expect((form as FormData).get('upload_id')).toBe('u1')
    expect((form as FormData).get('file')).toBeNull()
    expect(config).toEqual({ headers: { 'Content-Type': 'multipart/form-data' } })
    expect(progress).toHaveBeenLastCalledWith(1)
  })
})
