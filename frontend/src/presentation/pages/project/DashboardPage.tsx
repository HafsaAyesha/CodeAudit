import { useEffect, useState } from 'react'
import { Link } from 'react-router'
import type { Severity } from '../../../business/entities/auth'
import { errorDetail } from '../../../business/services/errors'
import type { Dashboard } from '../../../business/entities/findings'
import { findingsService } from '../../../business/services/findings'
import type { Analyser } from '../../../business/entities/projects'
import { Alert } from '../../components/Alert'
import {
  ANALYSER_NAME,
  ANALYSER_SHORT,
  STATUS_CLASS,
  STATUS_LABEL,
  formatDateTime,
  revisionLabel,
  scanDuration,
  scanTypeLabel,
} from '../../components/scanLabels'
import { useProject } from '../../../business/hooks/project'
import { Loading } from '../../components/Loading'

const SEVERITIES: Severity[] = ['CRITICAL', 'HIGH', 'MEDIUM', 'LOW']
const ANALYSERS: Analyser[] = ['STATIC', 'ML', 'ARCHITECTURE', 'SE_STANDARDS']

/** MK6.1: latest scan, Open findings by severity and analyser, changes and recent scans. */
export default function DashboardPage() {
  const { project, openStartScan } = useProject()
  const [data, setData] = useState<Dashboard | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    findingsService
      .dashboard(project.id)
      .then(setData)
      .catch((err) => setError(errorDetail(err).message))
  }, [project.id, project.has_active_work])

  if (error) return <div className="content"><Alert kind="error">{error}</Alert></div>
  if (!data) return <div className="content"><Loading /></div>

  const base = `/projects/${project.id}`
  const latest = data.latest_scan
  const maxAnalyser = Math.max(1, ...ANALYSERS.map((a) => data.open_by_analyser[a] ?? 0))

  return (
    <div className="content">
      {data.active_scan && (
        <Alert kind="info">
          Scan #{data.active_scan.scan_number} is running. <Link to={`${base}/scans`}>View progress</Link>
        </Alert>
      )}

      {!latest ? (
        <div className="card empty" style={{ textAlign: 'center' }}>
          <h3>No scans yet</h3>
          <p className="muted" style={{ marginBottom: 16 }}>
            Start a scan to analyse this project.
          </p>
          <button type="button" className="btn p" onClick={openStartScan} disabled={project.has_active_work}>
            Start Scan
          </button>
        </div>
      ) : (
        <>
          <div className="card" style={{ marginBottom: 16 }}>
            <div className="row">
              <h3 style={{ margin: 0 }}>Latest scan</h3>
              <span style={{ flex: 1 }} />
              {data.latest_completed_scan_number && (
                <Link className="btn p" to={`${base}/findings?scan=${data.latest_completed_scan_number}`}>
                  View Findings
                </Link>
              )}
            </div>
            <div className="row wrap" style={{ marginTop: 8, gap: 10 }}>
              <b>Scan #{latest.scan_number}</b>
              <span className="muted">
                · {scanTypeLabel(latest)} · {revisionLabel(latest)} · {formatDateTime(latest.started_at ?? latest.queued_at)}
                {scanDuration(latest) ? ` · ${scanDuration(latest)}` : ''}
              </span>
              <span className={`badge nb ${STATUS_CLASS[latest.status]}`}>{STATUS_LABEL[latest.status]}</span>
            </div>
            {latest.status === 'FAILED' && latest.failure_reason && (
              <p className="err-t">{latest.failure_reason}</p>
            )}
            <div className="grid4" style={{ marginTop: 16 }}>
              {SEVERITIES.map((s) => (
                <Link
                  key={s}
                  to={`${base}/findings?severity=${s}&status=OPEN`}
                  className="card sev-tile"
                  aria-label={`${data.open_by_severity[s]} open ${s.toLowerCase()} findings`}
                >
                  <div className="small b muted">{s}</div>
                  <div className={`sev-text-${s.toLowerCase()} big-num`}>{data.open_by_severity[s]}</div>
                  <div className="help" style={{ margin: 0 }}>
                    Open findings
                  </div>
                </Link>
              ))}
            </div>
          </div>

          <div className="dash-grid">
            <div className="card">
              <h3>Open findings by analyser</h3>
              {ANALYSERS.map((a) => {
                const n = data.open_by_analyser[a] ?? 0
                return (
                  // Only the Static Analysis Engine (M8) row is shown while the UI is scoped to M1, M5, M6 and M8.
                  <div key={a} className="row" style={{ marginBottom: 12 }} hidden={a !== 'STATIC'}>
                    <div className="row" style={{ width: 260 }}>
                      <span className={`badge a-${a.toLowerCase()}`}>{ANALYSER_SHORT[a]}</span>
                      <span>{ANALYSER_NAME[a]}</span>
                    </div>
                    <div className="bar" style={{ flex: 1, marginTop: 0 }}>
                      <div className={`fill-${a.toLowerCase()}`} style={{ width: `${(n / maxAnalyser) * 100}%` }} />
                    </div>
                    <b style={{ width: 36, textAlign: 'right' }}>{n}</b>
                  </div>
                )
              })}
            </div>
            <div className="card">
              <h3>Since previous scan</h3>
              {data.changes ? (
                <>
                  <p className="help" style={{ margin: '-6px 0 14px' }}>
                    {data.changes.compared_with
                      ? `Scan #${data.changes.scan_number} compared with Scan #${data.changes.compared_with.scan_number} (${
                          data.changes.compared_with.scan_type === 'FULL' ? 'Full' : 'Diff-aware'
                        })`
                      : `Scan #${data.changes.scan_number} is the first completed scan`}
                  </p>
                  <div className="grid2">
                    <div>
                      <div className="plus big-num">+{data.changes.new}</div>
                      <div className="muted small">New findings</div>
                    </div>
                    <div>
                      <div className="minus big-num">−{data.changes.fixed}</div>
                      <div className="muted small">Fixed (no longer reported)</div>
                    </div>
                  </div>
                </>
              ) : (
                <p className="muted">No completed scan yet.</p>
              )}
            </div>
          </div>

          <div className="card" style={{ padding: 0 }}>
            <div className="row" style={{ padding: '16px 20px' }}>
              <h3 style={{ margin: 0 }}>Recent scans</h3>
              <span style={{ flex: 1 }} />
              <Link to={`${base}/scans?tab=history`}>View all scans →</Link>
            </div>
            <table>
              <thead>
                <tr>
                  <th>Scan</th>
                  <th>Type</th>
                  <th>Revision</th>
                  <th>Started</th>
                  <th>Status</th>
                  <th>Open findings</th>
                </tr>
              </thead>
              <tbody>
                {data.recent_scans.map((s) => (
                  <tr key={s.id}>
                    <td className="b">#{s.scan_number}</td>
                    <td>{scanTypeLabel(s)}</td>
                    <td className="mono">{revisionLabel(s)}</td>
                    <td className="muted">{formatDateTime(s.started_at ?? s.queued_at)}</td>
                    <td>
                      <span className={`badge nb ${STATUS_CLASS[s.status]}`}>{STATUS_LABEL[s.status]}</span>
                    </td>
                    <td>{s.summary ? s.summary.open : '–'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
    </div>
  )
}
