import { useEffect, useState } from 'react'
import { Link } from 'react-router'
import { errorDetail } from '../../../../business/services/errors'
import type { FindingDetail } from '../../../../business/entities/findings'
import { findingsService } from '../../../../business/services/findings'
import type { Analyser } from '../../../../business/entities/projects'
import { Alert } from '../../../components/Alert'
import { ANALYSER_SHORT } from '../../../components/scanLabels'
import { Loading } from '../../../components/Loading'

type Props = {
  projectId: number
  findingId: string
  scanNumber: number
  onClose: () => void
  onStatus: (status: 'IGNORED' | 'OPEN') => void
  busy: boolean
  version: number
  fixBlocked: string | null
  onRequestFix: () => Promise<void>
}

type Evidence = Record<string, unknown>

function CodeBlock({ snippet, start, end }: { snippet: { start_line: number; code: string }; start: number | null; end: number | null }) {
  const lines = snippet.code.split('\n')
  return (
    <div className="code" aria-label="Code excerpt">
      {lines.map((text, i) => {
        const n = snippet.start_line + i
        const hl = start != null && n >= start && n <= (end ?? start)
        return (
          <div key={n} className={`ln${hl ? ' hl' : ''}`}>
            <span className="n">{n}</span>
            <span className="c">{text || ' '}</span>
          </div>
        )
      })}
    </div>
  )
}

/** The analyser-specific part of the evidence (FR8.12). */
function details(rule: string, ev: Evidence): string[] {
  const out: string[] = []
  if (rule.startsWith('CA-ARCH-')) {
    if (ev.from_layer) out.push(`Rule: ${String(ev.from_layer)} → ${String(ev.to_layer)} is not allowed · imports ${String(ev.imported_module)}`)
    if (Array.isArray(ev.cycle)) out.push(`Cycle: ${[...(ev.cycle as string[]), (ev.cycle as string[])[0]].join(' → ')}`)
    if (Array.isArray(ev.layers)) out.push(`Layers in the cycle: ${(ev.layers as string[]).join(', ')}`)
  }
  if (rule.startsWith('CA-SE-')) {
    for (const k of ['length', 'depth', 'complexity'] as const)
      if (ev[k] != null) out.push(`Measured ${String(ev[k])} · threshold ${String(ev.limit)}`)
    if (ev.duplicate_of && typeof ev.duplicate_of === 'object') {
      const d = ev.duplicate_of as { file: string; line: number }
      out.push(`Same code at ${d.file}:${d.line} (${String(ev.length)} lines)`)
    }
    if (ev.code) out.push(`pycodestyle ${String(ev.code)} · ${String(ev.count)} place${ev.count === 1 ? '' : 's'}${Array.isArray(ev.lines) ? ` (lines ${(ev.lines as number[]).join(', ')})` : ''}`)
  }
  if (rule.startsWith('CA-ML-')) {
    if (ev.function) out.push(`Function: ${String(ev.function)}`)
    if (Array.isArray(ev.top_predictions)) {
      const top = ev.top_predictions as { category: string; confidence: number }[]
      out.push(`Model scores: ${top.map((p) => `${p.category} ${p.confidence.toFixed(2)}`).join(', ')}`)
    }
    if (ev.threshold != null) out.push(`Reported at confidence ${String(ev.threshold)} or above · model ${String(ev.model_version || 'unversioned')}`)
  }
  if (Array.isArray(ev.sources) && ev.sources.length) out.push(`Detected by: ${(ev.sources as string[]).join(', ')}`)
  return out
}

/** MK8.2: one finding's location, code, evidence and status history. */
export default function FindingDrawer({
  projectId,
  findingId,
  scanNumber,
  onClose,
  onStatus,
  busy,
  version,
  fixBlocked,
  onRequestFix,
}: Props) {
  const [detail, setDetail] = useState<FindingDetail | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [fixError, setFixError] = useState<string | null>(null)
  const [fixing, setFixing] = useState(false)

  async function requestFix() {
    setFixing(true)
    setFixError(null)
    try {
      await onRequestFix()
    } catch (err) {
      setFixError(errorDetail(err).message)
      setFixing(false)
    }
  }

  useEffect(() => {
    let cancelled = false
    findingsService
      .detail(projectId, findingId, scanNumber)
      .then((d) => !cancelled && setDetail(d))
      .catch((err) => !cancelled && setError(errorDetail(err).message))
    return () => {
      cancelled = true
    }
  }, [projectId, findingId, scanNumber, version])

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && onClose()
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [onClose])

  const d = detail?.id === findingId ? detail : null
  const ev = (d?.evidence ?? {}) as Evidence
  const byAnalyser = (ev.by_analyser ?? {}) as Partial<Record<Analyser, Evidence>>

  return (
    <>
      <div className="drawer-back" onClick={onClose} />
      <aside className="drawer" role="dialog" aria-modal="true" aria-label="Finding details">
        {error && <div className="drawer-b"><Alert kind="error">{error}</Alert></div>}
        {!d && !error && <div className="drawer-b"><Loading /></div>}
        {d && (
          <>
            <div className="drawer-h">
              <div className="row">
                <span className={`badge sev-${d.severity.toLowerCase()}`}>{d.severity}</span>
                <span className="mono">{d.rule_id}</span>
                <span className={`badge nb ${d.status === 'OPEN' ? 's-open' : d.status === 'IGNORED' ? 's-ign' : 's-fixed'}`}>
                  {d.status[0] + d.status.slice(1).toLowerCase()}
                </span>
                <span style={{ flex: 1 }} />
                <button type="button" className="x" aria-label="Close" onClick={onClose}>
                  ×
                </button>
              </div>
              <h2 style={{ margin: '10px 0 6px' }}>{d.rule_name}</h2>
              <div className="row wrap">
                <span className="muted small">Reported by</span>
                {d.analysers.map((a) => (
                  <span key={a} className={`badge a-${a.toLowerCase()}`}>
                    {ANALYSER_SHORT[a]}
                  </span>
                ))}
                {d.analysers.length > 1 && (
                  <span className="help" style={{ margin: 0 }}>
                    Correlated: reported once by {d.analysers.length} analysers
                  </span>
                )}
              </div>
            </div>
            <div className="drawer-b">
              <div>
                <div className="small b muted">LOCATION</div>
                <div className="mono" style={{ wordBreak: 'break-all' }}>
                  {d.file_path}
                  {d.line_start ? `:${d.line_start}` : ''}
                  {d.line_end && d.line_end !== d.line_start ? `–${d.line_end}` : ''}
                </div>
              </div>
              {d.evidence.snippet?.code && (
                <CodeBlock snippet={d.evidence.snippet} start={d.line_start} end={d.line_end} />
              )}
              <div>
                <div className="small b muted" style={{ marginBottom: 6 }}>
                  EVIDENCE
                </div>
                <div className="row" style={{ alignItems: 'flex-start' }}>
                  <span className={`badge a-${d.analysers[0].toLowerCase()}`}>{ANALYSER_SHORT[d.analysers[0]]}</span>
                  <span>{d.message}</span>
                </div>
                {Object.entries(byAnalyser).map(([a, e]) => (
                  <div key={a} className="row" style={{ marginTop: 6, alignItems: 'flex-start' }}>
                    <span className={`badge a-${a.toLowerCase()}`}>{ANALYSER_SHORT[a as Analyser]}</span>
                    <span>{details(d.rule_id, e ?? {}).join(' · ') || 'Also reported here.'}</span>
                  </div>
                ))}
                {details(d.rule_id, ev).length > 0 && (
                  <ul className="inset" style={{ marginTop: 10, listStyle: 'none' }}>
                    {details(d.rule_id, ev).map((line) => (
                      <li key={line} className="small">
                        {line}
                      </li>
                    ))}
                  </ul>
                )}
                {d.confidence != null && <p className="small">Confidence {d.confidence.toFixed(2)}</p>}
                {d.rule_description && <p className="help">{d.rule_description}</p>}
              </div>
              <div>
                <div className="small b muted" style={{ marginBottom: 6 }}>
                  STATUS HISTORY
                </div>
                <div>
                  First reported in Scan #{d.first_scan_number}
                  {d.fixed_in_scan_number
                    ? ` → Fixed in Scan #${d.fixed_in_scan_number}`
                    : ` · ${d.status === 'IGNORED' ? 'Ignored' : 'still Open'} in Scan #${d.last_scan_number}`}
                </div>
              </div>
            </div>
            <div className="row drawer-f">
              {d.status === 'OPEN' && (
                <button type="button" className="btn" disabled={busy} onClick={() => onStatus('IGNORED')}>
                  Ignore
                </button>
              )}
              {d.status === 'IGNORED' && (
                <button type="button" className="btn" disabled={busy} onClick={() => onStatus('OPEN')}>
                  Reopen
                </button>
              )}
              <span style={{ flex: 1 }} />
              {fixError ? (
                <span className="err-t" style={{ margin: 0 }}>
                  {fixError}
                </span>
              ) : fixBlocked?.startsWith('Add an API key') ? (
                <Link to="/settings/ai-providers" className="help" style={{ margin: 0 }}>
                  {fixBlocked}
                </Link>
              ) : (
                (fixBlocked || d.status !== 'OPEN') && (
                  <span className="help" style={{ margin: 0 }}>
                    {fixBlocked ?? 'Only Open findings can be fixed.'}
                  </span>
                )
              )}
              <button
                type="button"
                className="btn p"
                disabled={!!fixBlocked || d.status !== 'OPEN' || fixing}
                onClick={requestFix}
              >
                {fixing ? 'Requesting…' : 'Request AI Fix'}
              </button>
            </div>
          </>
        )}
      </aside>
    </>
  )
}
