// Module 6 business rules in the UI (new): the checks made before an archive is sent (E3.19,
// FR3.17). Only .zip files up to 50 MB are accepted; anything else is refused with its reason and
// no upload starts. Archives above the 4 MB single-request size go in parts (Vercel's 4.5 MB
// request limit). The server re-checks everything (backend business_rules/repository_integration).
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { localReposApi, SINGLE_UPLOAD_BYTES } from '../../../src/persistence/api/endpoints/repositories'
import { MAX_UPLOAD_BYTES } from '../../../src/presentation/components/format'
import LocalReposTab from '../../../src/presentation/pages/settings/LocalReposTab'

vi.mock('../../../src/persistence/api/endpoints/repositories', async (orig) => ({
  ...(await orig<typeof import('../../../src/persistence/api/endpoints/repositories')>()),
  githubApi: { connection: vi.fn(), connect: vi.fn(), repositories: vi.fn(), branches: vi.fn(), revoke: vi.fn() },
  localReposApi: { list: vi.fn(), upload: vi.fn(), uploadVersion: vi.fn(), remove: vi.fn() },
}))

/** A .zip File that reports the given size without allocating it. */
function zipOfSize(bytes: number, name = 'big.zip') {
  const file = new File(['PK'], name, { type: 'application/zip' })
  Object.defineProperty(file, 'size', { value: bytes })
  return file
}

beforeEach(() => {
  vi.resetAllMocks()
  vi.mocked(localReposApi.list).mockResolvedValue([])
})

describe('upload limits', () => {
  it('allows archives up to 50 MB', () => {
    expect(MAX_UPLOAD_BYTES).toBe(50 * 1024 * 1024)
  })

  it('sends archives in parts above a size below the 4.5 MB request limit', () => {
    expect(SINGLE_UPLOAD_BYTES).toBeLessThan(4.5 * 1024 * 1024)
  })
})

describe('checks before upload (E3.19)', () => {
  // ATC-84
  it('rejects a non-zip file before uploading (E3.19)', async () => {
    render(<MemoryRouter><LocalReposTab /></MemoryRouter>)
    const user = userEvent.setup({ applyAccept: false })
    await user.upload(await screen.findByTestId('zip-input'), new File(['x'], 'repo.tar', { type: 'application/x-tar' }))
    expect(screen.getByText('Only .zip files are accepted.')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Upload' })).toBeDisabled()
    expect(localReposApi.upload).not.toHaveBeenCalled()
  })

  // ATC-82
  it('refuses an archive larger than 50 MB without uploading it', async () => {
    render(<MemoryRouter><LocalReposTab /></MemoryRouter>)
    const user = userEvent.setup()
    await user.upload(await screen.findByTestId('zip-input'), zipOfSize(MAX_UPLOAD_BYTES + 1))
    expect(screen.getByText('This archive is larger than 50 MB.')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Upload' })).toBeDisabled()
    expect(localReposApi.upload).not.toHaveBeenCalled()
  })

  // ATC-83
  it('accepts an archive of exactly 50 MB', async () => {
    render(<MemoryRouter><LocalReposTab /></MemoryRouter>)
    const user = userEvent.setup()
    await user.upload(await screen.findByTestId('zip-input'), zipOfSize(MAX_UPLOAD_BYTES, 'legacy-billing.zip'))
    expect(screen.queryByText('This archive is larger than 50 MB.')).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Upload' })).toBeEnabled()
  })

  it('checks the extension without regard to case', async () => {
    render(<MemoryRouter><LocalReposTab /></MemoryRouter>)
    const user = userEvent.setup()
    await user.upload(await screen.findByTestId('zip-input'), zipOfSize(10, 'LEGACY.ZIP'))
    expect(screen.queryByText('Only .zip files are accepted.')).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Upload' })).toBeEnabled()
  })
})
