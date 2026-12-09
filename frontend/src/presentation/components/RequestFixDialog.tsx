import { useState } from 'react'
import { Link } from 'react-router'
import type { Provider, ProviderName } from '../../business/entities/ai'
import { fixesService } from '../../business/services/ai'
import { errorDetail } from '../../business/services/errors'
import { Alert } from './Alert'

type Props = {
  projectId: number
  findingIds: string[]
  providers: Provider[]
  defaultProvider: ProviderName | null
  onClose: () => void
  onRequested: () => void
}

/** FR8.15: choose which verified provider generates the fixes, the default preselected. */
export default function RequestFixDialog({ projectId, findingIds, providers, defaultProvider, onClose, onRequested }: Props) {
  const verified = providers.filter((p) => p.status === 'VERIFIED')
  const [choice, setChoice] = useState<ProviderName | ''>(defaultProvider ?? verified[0]?.provider ?? '')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const chosen = verified.find((p) => p.provider === choice)

  async function submit() {
    if (!choice) return
    setBusy(true)
    setError(null)
    try {
      await fixesService.request(projectId, findingIds, choice)
      onRequested()
    } catch (err) {
      setError(errorDetail(err).message)
      setBusy(false)
    }
  }

  const n = findingIds.length
  return (
    <div className="overlay" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div className="card modal" role="dialog" aria-modal="true" aria-labelledby="request-fix-title">
        <div className="row modal-h">
          <h3 id="request-fix-title" style={{ margin: 0, fontSize: 18 }}>
            Request AI Fix
          </h3>
          <span style={{ flex: 1 }} />
          <button type="button" className="x" aria-label="Close" onClick={onClose}>
            ×
          </button>
        </div>
        <div className="modal-b">
          {error && <Alert kind="error">{error}</Alert>}
          <p style={{ marginTop: 0 }}>
            Generate {n === 1 ? 'a fix' : `fixes`} for {n} selected finding{n === 1 ? '' : 's'}.
          </p>
          <label className="l" htmlFor="fix-provider">
            Provider
          </label>
          <select
            id="fix-provider"
            className="in"
            value={choice}
            onChange={(e) => setChoice(e.target.value as ProviderName)}
          >
            {verified.map((p) => (
              <option key={p.provider} value={p.provider}>
                {p.label} · {p.model}
              </option>
            ))}
          </select>
          <div className="help">
            Only providers with a verified key are listed. <Link to="/settings/ai-providers">Manage keys</Link>
          </div>
          {chosen && (
            <div className="info" style={{ marginTop: 16 }}>
              Only each finding's evidence and the code around it are sent to {chosen.label}. Your whole repository is
              never sent. Usage is billed to your own {chosen.label} account.
            </div>
          )}
        </div>
        <div className="row modal-f">
          <button type="button" className="btn" onClick={onClose}>
            Cancel
          </button>
          <button type="button" className="btn p" disabled={!choice || busy} onClick={submit}>
            {busy ? 'Requesting…' : 'Request Fixes'}
          </button>
        </div>
      </div>
    </div>
  )
}
