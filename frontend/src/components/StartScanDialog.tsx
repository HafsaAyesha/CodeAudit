import { useEffect, useState } from 'react'
import { errorDetail } from '../api/client'
import type { Analyser, Project } from '../api/projects'
import { scansApi, type Scan, type ScanOptions } from '../api/scans'
import { formatDate } from '../lib/format'
import { ANALYSER_SHORT } from '../lib/scans'
import { Alert } from './Alert'

type Props = { project: Project; onClose: () => void; onStarted: (scan: Scan) => void }

/** MK6.2: choose the scan type and analysis modules, then start the scan (FR6.9 to FR6.14). */
export default function StartScanDialog({ project, onClose, onStarted }: Props) {
  const [options, setOptions] = useState<ScanOptions | null>(null)
  const [selected, setSelected] = useState<Analyser[]>([])
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    scansApi
      .options(project.id)
      .then((o) => {
        setOptions(o)
        // E6.5: every enabled analyser that can run here is ticked.
        setSelected(o.analysers.filter((a) => a.enabled && a.available).map((a) => a.id))
      })
      .catch((err) => setError(errorDetail(err).message))
  }, [project.id])

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && onClose()
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [onClose])

  const shown = options?.analysers.filter((a) => a.enabled) ?? []
  const none = options !== null && selected.length === 0

  function toggle(id: Analyser) {
    setSelected((s) => (s.includes(id) ? s.filter((x) => x !== id) : [...s, id]))
  }

  async function start() {
    setBusy(true)
    setError(null)
    try {
      onStarted(await scansApi.start(project.id, selected))
    } catch (err) {
      setError(errorDetail(err).message)
      setBusy(false)
    }
  }

  return (
    <div className="overlay" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div className="card modal" role="dialog" aria-modal="true" aria-labelledby="start-scan-title">
        <div className="row modal-h">
          <h3 id="start-scan-title" style={{ margin: 0, fontSize: 18 }}>
            Start scan
          </h3>
          <span style={{ flex: 1 }} />
          <button type="button" className="x" aria-label="Close" onClick={onClose}>
            ×
          </button>
        </div>
        <div className="modal-b">
          {error && <Alert kind="error">{error}</Alert>}
          {!options && !error && <p className="muted">Loading…</p>}
          {options && (
            <>
              <div className="row" style={{ alignItems: 'flex-start', gap: 24 }}>
                <div>
                  <label className="l">Scan type</label>
                  <div className="seg" role="group" aria-label="Scan type">
                    <button type="button" className="on" aria-pressed="true">
                      Full
                    </button>
                    {project.source_type === 'GITHUB' && (
                      <button
                        type="button"
                        disabled={!options.diff_aware_supported}
                        title={options.diff_aware_supported ? undefined : 'Diff-aware scans are not available yet.'}
                      >
                        Diff-aware
                      </button>
                    )}
                  </div>
                </div>
                <div>
                  <label className="l">Target</label>
                  <div className="mono" style={{ paddingTop: 6 }}>
                    {project.source_type === 'LOCAL'
                      ? `v${project.local_version}${
                          project.local_uploaded_at ? ` · uploaded ${formatDate(project.local_uploaded_at)}` : ''
                        }`
                      : `${project.branch} · latest commit`}
                  </div>
                </div>
              </div>
              {project.source_type === 'LOCAL' && (
                <p className="help" style={{ marginTop: -8, marginBottom: 16 }}>
                  Diff-aware scans and PR comments are available for GitHub projects only.
                </p>
              )}

              <label className="l">Analysis modules to run</label>
              <div className="grid2 tight" style={{ marginBottom: 6 }}>
                {shown.map((a) => (
                  <label
                    key={a.id}
                    className={`row mod-opt${a.available ? '' : ' off'}`}
                    title={a.unavailable_reason ?? undefined}
                  >
                    <input
                      type="checkbox"
                      checked={selected.includes(a.id)}
                      disabled={!a.available}
                      onChange={() => toggle(a.id)}
                    />
                    <span className={`badge a-${a.id.toLowerCase()}`}>{ANALYSER_SHORT[a.id]}</span>
                    <span>
                      {a.name}
                      {!a.available && <span className="help" style={{ display: 'block', margin: 0 }}>{a.unavailable_reason}</span>}
                    </span>
                  </label>
                ))}
              </div>
              <p className="help" style={{ marginBottom: 14 }}>
                Only analysers enabled for this project are listed. At least one is required.
              </p>
              {none && <p className="err-t">Select at least one analysis module.</p>}
              {selected.includes('ARCHITECTURE') && !options.has_layers && (
                <Alert kind="info">Only module dependency cycles will be checked.</Alert>
              )}
              {options.active_scan && <Alert kind="info">A scan is already running for this project.</Alert>}
            </>
          )}
        </div>
        <div className="row modal-f">
          <button type="button" className="btn" onClick={onClose}>
            Cancel
          </button>
          <button
            type="button"
            className="btn p"
            disabled={!options || none || busy || options.active_scan}
            onClick={start}
          >
            {busy ? 'Starting…' : 'Start Scan'}
          </button>
        </div>
      </div>
    </div>
  )
}
