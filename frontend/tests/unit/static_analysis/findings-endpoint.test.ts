// Module 8 results, unit tests (new): how the findings endpoint asks the API for a scan's
// findings and one finding's details. Arrays go as repeated keys (severity=X&severity=Y) and
// empty filters are left out, so the server receives exactly the filters the user chose.
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { api } from '../../../src/persistence/api/clients/http'
import { findingsApi } from '../../../src/persistence/api/endpoints/findings'

vi.mock('../../../src/persistence/api/clients/http', () => ({ api: { get: vi.fn(), post: vi.fn() } }))

const query = (call: unknown[]) => ((call[1] as { params: URLSearchParams }).params).toString()

describe('findings endpoint', () => {
  beforeEach(() => {
    vi.mocked(api.get).mockReset().mockResolvedValue({ data: { items: [] } })
  })

  it('sends list filters as repeated keys and leaves out empty ones', async () => {
    await findingsApi.list(7, 2, { severity: ['CRITICAL', 'HIGH'], file: '', status: ['OPEN'], sort: 'severity', order: 'asc' })
    const call = vi.mocked(api.get).mock.calls[0]
    expect(call[0]).toBe('/projects/7/findings')
    expect(query(call)).toBe('scan=2&severity=CRITICAL&severity=HIGH&status=OPEN&sort=severity&order=asc')
  })

  it('asks for the latest scan when no scan number is given', async () => {
    await findingsApi.list(7, undefined, { status: ['OPEN'] })
    expect(query(vi.mocked(api.get).mock.calls[0])).toBe('status=OPEN')
  })

  it('requests one finding for a given scan', async () => {
    await findingsApi.detail(7, 'abc', 3)
    const call = vi.mocked(api.get).mock.calls[0]
    expect(call[0]).toBe('/projects/7/findings/abc')
    expect(query(call)).toBe('scan=3')
  })
})
