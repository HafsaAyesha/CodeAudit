import { useEffect, useState, type FormEvent, type ReactNode } from 'react'
import { errorDetail } from '../../../business/services/errors'
import type { Provider, ProviderName, ProvidersOverview } from '../../../business/entities/ai'
import { providersService } from '../../../business/services/ai'
import { Alert } from '../../components/Alert'
import { ConfirmButton } from '../../components/ConfirmButton'

// E3.30: temporary failures (provider unreachable, timeout, rate limit) offer Retry. A rejected
// key, a used-up quota or an unavailable model needs a different key, so they don't.
const RETRY_CODES = ['provider_unreachable', 'provider_timeout', 'rate_limited', 'network']

// Card icons from MK3.4.
const ICONS: Record<ProviderName, ReactNode> = {
  GEMINI: <path d="M12 3l2 6 6 2-6 2-2 6-2-6-6-2 6-2z" />,
  OPENAI: <path d="M12 2l9 5v10l-9 5-9-5V7zM3 7l9 5 9-5M12 12v10" />,
  ANTHROPIC: (
    <>
      <circle cx="8" cy="15" r="4" />
      <path d="M11 12l9-9M17 6l3 3" />
    </>
  ),
}

const STATUS: Record<Provider['status'], [string, string]> = {
  VERIFIED: ['Verified', 's-ok'],
  INVALID: ['Invalid', 's-fail'],
  NOT_CONFIGURED: ['Not configured', 's-ign'],
}

function ProviderCard({ p, onChange }: { p: Provider; onChange: (o: ProvidersOverview) => void }) {
  const [replacing, setReplacing] = useState(false)
  const editing = replacing || p.status === 'NOT_CONFIGURED'
  const [key, setKey] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<{ message: string; retry: boolean } | null>(null)
  const [saved, setSaved] = useState(false)

  async function save(e?: FormEvent) {
    e?.preventDefault()
    if (!key.trim()) return
    setBusy(true)
    setError(null)
    setSaved(false)
    try {
      onChange(await providersService.save(p.provider, key.trim()))
      setKey('')
      setReplacing(false)
      setSaved(true)
    } catch (err) {
      const d = errorDetail(err)
      setError({ message: d.fields?.api_key ?? d.message, retry: RETRY_CODES.includes(d.code) })
    } finally {
      setBusy(false)
    }
  }

  async function remove() {
    setBusy(true)
    setError(null)
    try {
      onChange(await providersService.remove(p.provider))
      setSaved(false)
    } catch (err) {
      setError({ message: errorDetail(err).message, retry: false })
    } finally {
      setBusy(false)
    }
  }

  const [label, cls] = STATUS[p.status]
  return (
    <form className="card col" style={{ gap: 12 }} onSubmit={save} aria-label={p.label}>
      <div className="row">
        <svg className="card-ico" viewBox="0 0 24 24" aria-hidden="true">
          {ICONS[p.provider]}
        </svg>
        <h3 style={{ margin: 0 }}>{p.label}</h3>
        <span style={{ flex: 1 }} />
        <span className={`badge nb ${cls}`}>{label}</span>
      </div>
      <div>
        <div className="small muted">Model</div>
        <div className="mono">{p.model}</div>
      </div>
      <div>
        <label className="l" htmlFor={`key-${p.provider}`}>
          API key
        </label>
        {editing ? (
          <input
            id={`key-${p.provider}`}
            className={`in mono${error ? ' err' : ''}`}
            type="password"
            autoComplete="off"
            placeholder="Paste your API key"
            value={key}
            onChange={(e) => setKey(e.target.value)}
          />
        ) : (
          <div className={`in mono${p.status === 'INVALID' ? ' err' : ''}`} id={`key-${p.provider}`}>
            ••••••••••••{p.key_last_four}
          </div>
        )}
        {p.status === 'INVALID' && !editing && (
          <div className="err-t">The provider rejected this key. {p.status_reason ?? 'Replace this key to use it again.'}</div>
        )}
        {error && <div className="err-t">{error.message}</div>}
        {saved && <div className="help">Key verified and saved.</div>}
      </div>
      <div className="row" style={{ marginTop: 'auto', paddingTop: 8 }}>
        {editing ? (
          <>
            <button className="btn p" type="submit" disabled={busy || !key.trim()}>
              {busy ? 'Checking…' : error?.retry ? 'Retry' : 'Save Key'}
            </button>
            {p.status !== 'NOT_CONFIGURED' && (
              <button className="btn" type="button" disabled={busy} onClick={() => setReplacing(false)}>
                Cancel
              </button>
            )}
          </>
        ) : (
          <>
            <button className="btn" type="button" onClick={() => setReplacing(true)}>
              Replace Key
            </button>
            <ConfirmButton
              label="Remove Key"
              confirmLabel="Remove"
              question={`Remove the ${p.label} API key?`}
              disabled={busy}
              onConfirm={remove}
            />
          </>
        )}
      </div>
    </form>
  )
}

/** MK3.4: the three supported providers, their keys and the default (FR3.22 to FR3.26). */
export default function AIProvidersTab() {
  const [data, setData] = useState<ProvidersOverview | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [picked, setPicked] = useState<ProviderName | ''>('')
  const [notice, setNotice] = useState<string | null>(null)
  const [defaultError, setDefaultError] = useState<string | null>(null)

  useEffect(() => {
    providersService
      .list()
      .then(setData)
      .catch((err) => setError(errorDetail(err).message))
  }, [])

  if (error) return <Alert kind="error">{error}</Alert>
  if (!data) return <div className="muted">Loading…</div>
  const verified = data.providers.filter((p) => p.status === 'VERIFIED')
  const choice = verified.some((p) => p.provider === picked) ? picked : (data.default_provider ?? '')

  async function saveDefault() {
    if (!choice) return
    setNotice(null)
    setDefaultError(null)
    try {
      setData(await providersService.setDefault(choice))
      setNotice('Default provider saved.')
    } catch (err) {
      setDefaultError(errorDetail(err).message)
    }
  }

  return (
    <>
      <p className="muted" style={{ marginBottom: 16 }}>
        AI fixes use your own API key with one of these providers. CodeAudit chooses the model for each provider.
      </p>
      <div className="grid3" style={{ marginBottom: 20 }}>
        {data.providers.map((p) => (
          <ProviderCard key={p.provider} p={p} onChange={setData} />
        ))}
      </div>
      <div className="card" style={{ marginBottom: 16 }}>
        <label className="l" htmlFor="default-provider">
          Default provider for AI fixes
        </label>
        <div className="row">
          <select
            id="default-provider"
            className="in"
            style={{ width: 280 }}
            value={choice}
            disabled={verified.length === 0}
            onChange={(e) => setPicked(e.target.value as ProviderName)}
          >
            {verified.length === 0 && <option value="">No verified provider</option>}
            {verified.map((p) => (
              <option key={p.provider} value={p.provider}>
                {p.label}
              </option>
            ))}
          </select>
          <button
            className="btn p"
            type="button"
            disabled={!choice || choice === data.default_provider}
            onClick={saveDefault}
          >
            Save
          </button>
        </div>
        <div className="help">
          {verified.length === 0
            ? 'AI fixes are unavailable until a key is verified.'
            : 'Only verified providers are listed.'}
        </div>
        {notice && <div className="help">{notice}</div>}
        {defaultError && <div className="err-t">{defaultError}</div>}
      </div>
      <div className="info">
        <span>{data.notice}</span>
      </div>
    </>
  )
}
