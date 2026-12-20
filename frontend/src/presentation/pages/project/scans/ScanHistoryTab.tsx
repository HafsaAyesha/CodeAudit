import { useEffect, useState } from 'react'
import { Link } from 'react-router'
import { errorDetail } from '../../../../business/services/errors'
import type { HistoryFilter, Scan, ScanStatus } from '../../../../business/entities/scans'
import { scansService } from '../../../../business/services/scans'
import { Alert } from '../../../components/Alert'
import {
  ANALYSER_SHORT,
  isVisibleAnalyser,
  STATUS_CLASS,
  STATUS_LABEL,
  formatDateTime,
  revisionLabel,
  scanDuration,
  scanTypeLabel,
} from '../../../components/scanLabels'
import { useProject } from '../../../../business/hooks/project'
import { Loading } from '../../../components/Loading'

const TYPES: { label: string; value: HistoryFilter['scan_type'] }[] = [
  { label: 'All', value: undefined },
  { label: 'Full', value: 'FULL' },
  { label: 'Diff-aware', value: 'DIFF_AWARE' },
]

/** MK7.2: every scan of the project, newest first, filterable by type and status (FR7.5, FR7.6). */
export default function ScanHistoryTab() {
  const { project } = useProject()
  const [filter, setFilter] = useState<HistoryFilter>({})
  const [scans, setScans] = useState<Scan[] | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    let cancelled = false
    scansService
      .history(project.id, filter)
      .then((s) => !cancelled && setScans(s))
      .catch((err) => !cancelled && setError(errorDetail(err).message))
    return () => {
      cancelled = true
    }
  }, [project.id, filter])

  return (
    <>
      <div className="row wrap" style={{ marginBottom: 16 }}>
        <span className="muted">Type</span>
        <div className="seg sm" role="group" aria-label="Scan type" style={{ marginBottom: 0 }}>
          {TYPES.map((t) => (
            <button
              key={t.label}
              type="button"
              className={filter.scan_type === t.value ? 'on' : ''}
              aria-pressed={filter.scan_type === t.value}
              onClick={() => setFilter({ ...filter, scan_type: t.value })}
            >
              {t.label}
            </button>
          ))}
        </div>
        <label className="muted" htmlFor="status-filter" style={{ marginLeft: 12 }}>
          Status
        </label>
        <select
          id="status-filter"
          className="in sm"
          style={{ width: 220 }}
          value={filter.status ?? ''}
          onChange={(e) => setFilter({ ...filter, status: (e.target.value || undefined) as ScanStatus | undefined })}
        >
          <option value="">All statuses</option>
          {(Object.keys(STATUS_LABEL) as ScanStatus[]).map((s) => (
            <option key={s} value={s}>
              {STATUS_LABEL[s]}
            </option>
          ))}
        </select>
      </div>
      {error && <Alert kind="error">{error}</Alert>}
      {scans === null && !error && <Loading />}
      {scans && scans.length === 0 && (
        <div className="card empty" style={{ textAlign: 'center' }}>
          <p className="muted">{filter.scan_type || filter.status ? 'No scans match these filters.' : 'No scans yet.'}</p>
        </div>
      )}
      {scans && scans.length > 0 && (
        <div className="tw" style={{ fontSize: 13, overflowX: 'auto' }}>
          <table>
            <thead>
              <tr>
                <th>Scan</th>
                <th>Type</th>
                <th>PR</th>
                <th>Revision</th>
                <th>Analysers</th>
                <th>Started</th>
                <th>Duration</th>
                <th>Status</th>
                <th>New</th>
                <th>Fixed</th>
                <th>Open</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {scans.map((scan) => {
                const done = scan.status === 'COMPLETED' || scan.status === 'COMPLETED_WITH_WARNINGS'
                return (
                  <tr key={scan.id}>
                    <td className="b">#{scan.scan_number}</td>
                    <td>{scanTypeLabel(scan)}</td>
                    <td>
                      {scan.pr_number ? `PR #${scan.pr_number}` : scan.diff ? `${scan.diff.base_ref}…${scan.diff.head_ref}` : '–'}
                      {scan.summary?.pr_comments_posted != null && (
                        <div className="help" style={{ margin: 0 }}>
                          {scan.summary.pr_comments_posted} comment{scan.summary.pr_comments_posted === 1 ? '' : 's'} posted
                        </div>
                      )}
                    </td>
                    <td className="mono">{revisionLabel(scan)}</td>
                    <td style={{ whiteSpace: 'nowrap' }}>
                      {scan.selected_analysers.filter(isVisibleAnalyser).map((a) => (
                        <span key={a} className={`badge a-${a.toLowerCase()}`} style={{ marginRight: 4 }}>
                          {ANALYSER_SHORT[a]}
                        </span>
                      ))}
                    </td>
                    <td className="muted small">{formatDateTime(scan.started_at ?? scan.queued_at)}</td>
                    <td className="mono">{scanDuration(scan) ?? '–'}</td>
                    <td>
                      <span className={`badge nb ${STATUS_CLASS[scan.status]}`}>{STATUS_LABEL[scan.status]}</span>
                      {scan.status === 'FAILED' && scan.failure_reason && (
                        <div className="err-t">{scan.failure_reason}</div>
                      )}
                    </td>
                    <td className="plus">{scan.summary ? `+${scan.summary.new}` : '–'}</td>
                    <td className="minus">{scan.summary ? (scan.summary.fixed ? `−${scan.summary.fixed}` : '0') : '–'}</td>
                    <td className="b">{scan.summary ? scan.summary.open : '–'}</td>
                    <td>
                      {done && (
                        <Link
                          to={`/projects/${project.id}/findings?scan=${scan.scan_number}`}
                          style={{ whiteSpace: 'nowrap' }}
                        >
                          View Findings
                        </Link>
                      )}
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      )}
      <p className="help" style={{ marginTop: 10 }}>
        Newest first. Scan history is kept until the project is deleted.
      </p>
    </>
  )
}
