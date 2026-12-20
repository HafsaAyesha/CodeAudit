import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router'
import { errorDetail } from '../../../../business/services/errors'
import type { Scan, ScanStage } from '../../../../business/entities/scans'
import { isActive } from '../../../../business/rules/scans'
import { scansService } from '../../../../business/services/scans'
import { Alert } from '../../../components/Alert'
import {
  ANALYSER_NAME,
  isVisibleAnalyser,
  ANALYSER_SHORT,
  RUN_LABEL,
  STATUS_CLASS,
  STATUS_LABEL,
  formatDateTime,
  formatDuration,
  revisionLabel,
  scanDuration,
  scanTypeLabel,
} from '../../../components/scanLabels'
import { useProject } from '../../../../business/hooks/project'
import { Loading } from '../../../components/Loading'

export const POLL_MS = 5000

const STEPS: { label: string; stage: ScanStage | 'QUEUED' }[] = [
  { label: 'Queued', stage: 'QUEUED' },
  { label: 'Fetching', stage: 'PREPARING_SNAPSHOT' },
  { label: 'Indexing', stage: 'INDEXING' },
  { label: 'Analysing', stage: 'ANALYSING' },
  { label: 'Aggregating', stage: 'AGGREGATING' },
]

function stepIndex(scan: Scan) {
  if (scan.status === 'QUEUED') return 0
  if (scan.status === 'RUNNING') return Math.max(1, STEPS.findIndex((s) => s.stage === scan.current_stage))
  if (scan.status === 'FAILED') {
    const i = STEPS.findIndex((s) => s.stage === scan.current_stage)
    return i < 0 ? 1 : i
  }
  return STEPS.length
}

function Stepper({ scan }: { scan: Scan }) {
  const at = stepIndex(scan)
  const failed = scan.status === 'FAILED'
  return (
    <div className="stepper" aria-label="Scan progress">
      {STEPS.map((step, i) => {
        const state = i < at ? 'done' : i === at ? (failed ? 'failed' : 'now') : 'todo'
        return (
          <div key={step.label} style={{ display: 'contents' }}>
            {i > 0 && <div className={`link-line${i <= at ? ' done' : ''}`} />}
            <div className={`step ${state}`} aria-current={state === 'now' ? 'step' : undefined}>
              <div className="dot">{state === 'done' ? '✓' : state === 'failed' ? '!' : ''}</div>
              <span className="small">{step.label}</span>
            </div>
          </div>
        )
      })}
    </div>
  )
}

function useNow(active: boolean) {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    if (!active) return
    const t = setInterval(() => setNow(Date.now()), 1000)
    return () => clearInterval(t)
  }, [active])
  return now
}

/** MK7.1: the running scan with live progress, or else the latest scan's result (E7.1 to E7.7). */
export default function CurrentScanTab() {
  const { project, refresh } = useProject()
  const [scan, setScan] = useState<Scan | null | undefined>(undefined)
  const [error, setError] = useState<string | null>(null)
  const wasActive = useRef(false)
  const runRequested = useRef(new Set<number>())
  const active = isActive(scan)
  const now = useNow(active)

  useEffect(() => {
    let cancelled = false
    let timer: ReturnType<typeof setTimeout> | undefined
    const load = () =>
      scansService
        .current(project.id)
        .then((s) => {
          if (cancelled) return
          setScan(s)
          setError(null)
          if (isActive(s)) {
            wasActive.current = true
            timer = setTimeout(load, POLL_MS)
          } else if (wasActive.current) {
            wasActive.current = false
            refresh() // the header's Start Scan button and counts change when a scan ends
          }
        })
        .catch((err) => {
          if (cancelled) return
          setError(errorDetail(err).message)
          timer = setTimeout(load, POLL_MS)
        })
    load()
    return () => {
      cancelled = true
      clearTimeout(timer)
    }
  }, [project.id, project.has_active_work, refresh])

  // A server with no scan worker runs a queued scan when the app asks (once per scan). Where a
  // worker runs scans the server answers 409, which is ignored; polling shows the progress.
  const queuedId = scan?.status === 'QUEUED' ? scan.id : null
  const queuedNumber = scan?.scan_number
  useEffect(() => {
    if (queuedId === null || queuedNumber === undefined || runRequested.current.has(queuedId)) return
    runRequested.current.add(queuedId)
    scansService.run(project.id, queuedNumber).catch(() => undefined)
  }, [queuedId, queuedNumber, project.id])

  if (scan === undefined) return error ? <Alert kind="error">{error}</Alert> : <Loading />
  if (scan === null)
    return (
      <div className="card empty" style={{ textAlign: 'center' }}>
        <h3>No scans yet</h3>
        <p className="muted">Start a scan to analyse this project.</p>
      </div>
    )

  const finished = !active
  const summary = scan.summary
  return (
    <>
      {error && <Alert kind="error">{error}</Alert>}
      <div className="card" style={{ marginBottom: 16 }}>
        <div className="row wrap">
          <h3 style={{ margin: 0 }}>
            Scan #{scan.scan_number} · {scanTypeLabel(scan)}
            {scan.pr_number ? ` · PR #${scan.pr_number}` : ''}
          </h3>
          <span className={`badge nb ${STATUS_CLASS[scan.status]}`}>{STATUS_LABEL[scan.status]}</span>
          {scan.started_at && (
            <span className="muted">
              {active ? 'Elapsed' : 'Duration'} {scanDuration(scan, now)}
            </span>
          )}
          {finished && scan.status !== 'FAILED' && (
            <>
              <span style={{ flex: 1 }} />
              <Link className="btn p" to={`/projects/${project.id}/findings?scan=${scan.scan_number}`}>
                View Findings
              </Link>
            </>
          )}
        </div>
        <div className="row wrap" style={{ marginTop: 8, gap: 8 }}>
          <span className="muted">Scope:</span>
          {scan.diff ? (
            <>
              <span className="badge nb br">{scan.diff.head_ref}</span>→<span className="badge nb br">{scan.diff.base_ref}</span>
            </>
          ) : project.source_type === 'GITHUB' ? (
            <span className="badge nb br">{scan.source_context.replace(/^branch:/, '')}</span>
          ) : (
            <span className="badge nb src">{project.local_repository_name}</span>
          )}
          <span className="mono muted">
            · {project.source_type === 'GITHUB' ? 'head ' : ''}
            {revisionLabel(scan)}
            {scan.changed_file_count != null
              ? ` · ${scan.changed_file_count} changed Python file${scan.changed_file_count === 1 ? '' : 's'}`
              : summary
                ? ` · ${summary.parsed_files} Python files`
                : ''}{' '}
            · queued {formatDateTime(scan.queued_at)}
          </span>
          {scan.diff?.pr_comments && <span className="help" style={{ margin: 0 }}>PR comments on</span>}
        </div>
        <Stepper scan={scan} />
      </div>

      {scan.status === 'FAILED' && (
        <Alert kind="error">
          Scan failed: {scan.failure_reason ?? 'Unknown error.'} Finding statuses are unchanged.
        </Alert>
      )}

      {summary && (
        <div className="card" style={{ marginBottom: 16 }}>
          <h3>Result</h3>
          <div className="row wrap" style={{ gap: 32 }}>
            {(['CRITICAL', 'HIGH', 'MEDIUM', 'LOW'] as const).map((s) => (
              <div key={s}>
                <div className="small b muted">{s}</div>
                <div className={`sev-text-${s.toLowerCase()}`} style={{ fontSize: 28, fontWeight: 700 }}>
                  {summary.by_severity[s]}
                </div>
              </div>
            ))}
            <div>
              <div className="small b muted">NEW</div>
              <div className="plus" style={{ fontSize: 28, fontWeight: 700 }}>+{summary.new}</div>
            </div>
            <div>
              <div className="small b muted">FIXED</div>
              <div className="minus" style={{ fontSize: 28, fontWeight: 700 }}>−{summary.fixed}</div>
            </div>
          </div>
          <p className="help">
            {summary.open} open findings reported by this scan
            {summary.reopened ? `, ${summary.reopened} reopened` : ''}.
          </p>
        </div>
      )}

      <div className="card" style={{ padding: 0, marginBottom: 16 }}>
        <div style={{ padding: '16px 20px' }}>
          <h3 style={{ margin: 0 }}>Analysers</h3>
        </div>
        <table>
          <thead>
            <tr>
              <th>Analyser</th>
              <th>Status</th>
              <th>Duration</th>
            </tr>
          </thead>
          <tbody>
            {scan.analyser_runs.filter((run) => isVisibleAnalyser(run.analyser)).map((run) => {
              const [label, cls] = RUN_LABEL[run.status]
              return (
                <tr key={run.analyser}>
                  <td>
                    <div className="row">
                      <span className={`badge a-${run.analyser.toLowerCase()}`}>{ANALYSER_SHORT[run.analyser]}</span>
                      {ANALYSER_NAME[run.analyser]}
                    </div>
                  </td>
                  <td>
                    <span className={`badge nb ${cls}`}>{label}</span>
                  </td>
                  <td className="mono">{run.duration_ms != null ? formatDuration(run.duration_ms) : '–'}</td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>

      {scan.warnings.length > 0 && (
        <div className="warnbox">
          <h4>Warnings ({scan.warnings.length})</h4>
          <ul>
            {scan.warnings.map((w, i) => (
              <li key={i}>{w.message}</li>
            ))}
          </ul>
        </div>
      )}
      {active && <p className="help">You can leave this page. The scan keeps running.</p>}
    </>
  )
}
