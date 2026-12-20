import { useCallback, useEffect, useMemo, useState } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router'
import type { ProvidersOverview } from '../../../../business/entities/ai'
import { AI_FIXES_UNAVAILABLE, MAX_FIXES_PER_REQUEST, aiFixesEnabled } from '../../../../business/rules/fixes'
import { fixesService, providersService } from '../../../../business/services/ai'
import type { FindingStatus, Severity } from '../../../../business/entities/auth'
import { errorDetail } from '../../../../business/services/errors'
import type { Finding, FindingFilters, FindingsPage as Page, SortKey } from '../../../../business/entities/findings'
import { findingsService } from '../../../../business/services/findings'
import type { Analyser } from '../../../../business/entities/projects'
import { Alert } from '../../../components/Alert'
import RequestFixDialog from '../../../components/RequestFixDialog'
import { useAuth } from '../../../../business/state/auth'
import { ANALYSER_SHORT, formatDateTime } from '../../../components/scanLabels'
import { useProject } from '../../../../business/hooks/project'
import ExportMenu from './ExportMenu'
import FindingDrawer from './FindingDrawer'
import { Loading } from '../../../components/Loading'

const SEVERITIES: Severity[] = ['CRITICAL', 'HIGH', 'MEDIUM', 'LOW']
const STATUSES: FindingStatus[] = ['OPEN', 'IGNORED', 'FIXED']
const STATUS_TEXT: Record<FindingStatus, [string, string]> = {
  OPEN: ['Open', 's-open'],
  IGNORED: ['Ignored', 's-ign'],
  FIXED: ['Fixed', 's-fixed'],
}
const FILTER_KEYS = ['severity', 'category', 'file', 'analyser', 'status'] as const
const COLUMNS: { key: SortKey; label: string }[] = [
  { key: 'severity', label: 'Severity' },
  { key: 'category', label: 'Category' },
  { key: 'rule', label: 'Rule / Class' },
  { key: 'file', label: 'File:Line' },
  { key: 'source', label: 'Source' },
  { key: 'status', label: 'Status' },
  { key: 'confidence', label: 'Confidence' },
]

function location(f: Finding) {
  return f.line_start ? `${f.file_path}:${f.line_start}` : f.file_path
}

/** Reads the filters from the URL. With none set, the user's defaults apply (FR3.4, FR8.1). */
function useFilters() {
  const [params, setParams] = useSearchParams()
  const { user } = useAuth()
  const explicit = params.get('filtered') === '1' || FILTER_KEYS.some((k) => params.has(k))
  const filters: FindingFilters = useMemo(() => {
    if (!explicit) {
      const d = user?.default_findings_filters
      const hasDefaults = !!d && (d.severity.length > 0 || d.status.length > 0)
      return hasDefaults
        ? { severity: d.severity, status: d.status, sort: 'severity', order: 'asc' }
        : { status: ['OPEN'], sort: 'severity', order: 'asc' }
    }
    return {
      severity: params.getAll('severity') as Severity[],
      category: params.getAll('category'),
      file: params.get('file') ?? undefined,
      analyser: params.getAll('analyser') as Analyser[],
      status: params.getAll('status') as FindingStatus[],
      sort: (params.get('sort') as SortKey) ?? 'severity',
      order: (params.get('order') as 'asc' | 'desc') ?? 'asc',
    }
  }, [params, explicit, user])
  const scanParam = params.get('scan')
  const scan = scanParam ? Number(scanParam) : undefined

  const update = useCallback(
    (next: Partial<FindingFilters> & { scan?: number }) => {
      const merged = { ...filters, ...next }
      const p = new URLSearchParams()
      p.set('filtered', '1')
      const s = 'scan' in next ? next.scan : scan
      if (s) p.set('scan', String(s))
      for (const k of ['severity', 'category', 'analyser', 'status'] as const)
        (merged[k] ?? []).forEach((v) => p.append(k, v))
      if (merged.file) p.set('file', merged.file)
      if (merged.sort && merged.sort !== 'severity') p.set('sort', merged.sort)
      if (merged.order === 'desc') p.set('order', 'desc')
      setParams(p, { replace: true })
    },
    [filters, scan, setParams],
  )
  return { filters, scan, update }
}

function FilterSelect({
  label,
  values,
  options,
  onChange,
}: {
  label: string
  values: string[]
  options: { value: string; label: string }[]
  onChange: (v: string[]) => void
}) {
  const current = values.length === 1 ? values[0] : values.length > 1 ? '__many' : ''
  return (
    <select
      className="in sm"
      aria-label={label}
      value={current}
      onChange={(e) => onChange(e.target.value ? [e.target.value] : [])}
    >
      <option value="">{label}: All</option>
      {values.length > 1 && <option value="__many">{label}: {values.length} selected</option>}
      {options.map((o) => (
        <option key={o.value} value={o.value}>
          {label}: {o.label}
        </option>
      ))}
    </select>
  )
}

/** MK8.1: one scan's findings with filters, sorting, selection, Ignore/Reopen and export. */
export default function FindingsPage() {
  const { project, refresh } = useProject()
  const { filters, scan, update } = useFilters()
  const [page, setPage] = useState<Page | null>(null)
  const [error, setError] = useState<{ code: string; message: string } | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [selected, setSelected] = useState<Set<string>>(new Set())
  const [openId, setOpenId] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [reload, setReload] = useState(0)
  const [ai, setAi] = useState<ProvidersOverview | null>(null)
  const [requesting, setRequesting] = useState(false)
  const navigate = useNavigate()

  const aiFixes = aiFixesEnabled()

  useEffect(() => {
    if (!aiFixes) return
    providersService
      .list()
      .then(setAi)
      .catch(() => setAi(null))
  }, [aiFixes])

  useEffect(() => {
    let cancelled = false
    findingsService
      .list(project.id, scan, filters)
      .then((p) => {
        if (cancelled) return
        setPage(p)
        setError(null)
        // Keep only selected findings that are still shown.
        setSelected((sel) => new Set([...sel].filter((id) => p.items.some((i) => i.id === id))))
      })
      .catch((err) => !cancelled && setError(errorDetail(err)))
    return () => {
      cancelled = true
    }
  }, [project.id, scan, filters, reload])

  async function changeStatus(ids: string[], status: 'IGNORED' | 'OPEN') {
    setBusy(true)
    try {
      const res = await findingsService.setStatus(project.id, ids, status)
      setNotice(res.message)
      setSelected(new Set())
      setReload((n) => n + 1)
      refresh() // header and dashboard counts
    } catch (err) {
      setNotice(null)
      setError(errorDetail(err))
    } finally {
      setBusy(false)
    }
  }

  if (error?.code === 'no_completed_scan')
    return (
      <div className="content">
        <h1>Findings</h1>
        <div className="card empty" style={{ textAlign: 'center', marginTop: 16 }}>
          <h3>No completed scan yet</h3>
          <p className="muted">Findings appear here after a scan completes.</p>
        </div>
      </div>
    )
  if (!page) return <div className="content">{error ? <Alert kind="error">{error.message}</Alert> : <Loading />}</div>

  const items = page.items
  const chosen = items.filter((i) => selected.has(i.id))
  const allOpen = chosen.length > 0 && chosen.every((i) => i.status === 'OPEN')
  const allIgnored = chosen.length > 0 && chosen.every((i) => i.status === 'IGNORED')
  const hasProvider = !!ai?.providers.some((p) => p.status === 'VERIFIED')
  // FR8.8, FR8.15: why Request AI Fix is unavailable, if it is.
  const fixBlocked = !aiFixes
    ? AI_FIXES_UNAVAILABLE
    : !hasProvider
      ? 'Add an API key in Profile and Settings to use AI fixes'
      : !page.is_latest
        ? 'AI fixes are available for the latest scan only.'
        : null
  const selectionBlocked =
    fixBlocked ??
    (!allOpen
      ? 'Only Open findings can be fixed.'
      : chosen.length > MAX_FIXES_PER_REQUEST
        ? `Select at most ${MAX_FIXES_PER_REQUEST} findings per request.`
        : null)

  async function requestDrawerFix(findingId: string) {
    if (!aiFixes) throw new Error(AI_FIXES_UNAVAILABLE)
    // MK8.2 uses the default provider.
    await fixesService.request(project.id, [findingId])
    navigate(`/projects/${project.id}/fixes`)
  }

  const allShownSelected = items.length > 0 && items.every((i) => selected.has(i.id))

  function toggle(id: string) {
    setSelected((s) => {
      const next = new Set(s)
      if (next.has(id)) next.delete(id)
      else next.add(id)
      return next
    })
  }

  function sortBy(key: SortKey) {
    // E8.3: a second click reverses the order.
    update({ sort: key, order: filters.sort === key && filters.order !== 'desc' ? 'desc' : 'asc' })
  }

  return (
    <div className="content">
      <div className="row wrap" style={{ marginBottom: 16 }}>
        <h1>Findings</h1>
        <span style={{ flex: 1 }} />
        <label className="muted" htmlFor="scan-select">
          Scan
        </label>
        <select
          id="scan-select"
          className="in sm"
          style={{ width: 'auto' }}
          value={page.scan.scan_number}
          onChange={(e) => update({ scan: Number(e.target.value) })}
        >
          {page.scans.map((s, i) => (
            <option key={s.scan_number} value={s.scan_number}>
              Scan #{s.scan_number}
              {i === 0 ? ' (latest)' : ''}
              {s.finished_at ? ` · ${formatDateTime(s.finished_at)}` : ''}
            </option>
          ))}
        </select>
        <ExportMenu
          projectId={project.id}
          scanNumber={page.scan.scan_number}
          filters={filters}
          architectureRan={page.architecture_ran}
        />
      </div>

      <div className="filters">
        <FilterSelect
          label="Severity"
          values={filters.severity ?? []}
          options={SEVERITIES.map((s) => ({ value: s, label: s[0] + s.slice(1).toLowerCase() }))}
          onChange={(v) => update({ severity: v as Severity[] })}
        />
        <FilterSelect
          label="Category"
          values={filters.category ?? []}
          options={page.facets.categories.map((c) => ({ value: c, label: c }))}
          onChange={(v) => update({ category: v })}
        />
        <FilterSelect
          label="File"
          values={filters.file ? [filters.file] : []}
          options={page.facets.files.map((f) => ({ value: f, label: f }))}
          onChange={(v) => update({ file: v[0] ?? undefined })}
        />
        <FilterSelect
          label="Analysis source"
          values={filters.analyser ?? []}
          options={page.facets.analysers.map((a) => ({ value: a, label: ANALYSER_SHORT[a] }))}
          onChange={(v) => update({ analyser: v as Analyser[] })}
        />
        <FilterSelect
          label="Status"
          values={filters.status ?? []}
          options={STATUSES.map((s) => ({ value: s, label: STATUS_TEXT[s][0] }))}
          onChange={(v) => update({ status: v as FindingStatus[] })}
        />
        <button
          type="button"
          className="link small"
          onClick={() => update({ severity: [], category: [], file: undefined, analyser: [], status: [] })}
        >
          Clear filters
        </button>
      </div>

      {notice && <Alert kind="success">{notice}</Alert>}
      {error && <Alert kind="error">{error.message}</Alert>}

      {chosen.length > 0 && (
        <div className="row selbar" role="region" aria-label="Selection">
          <b>{chosen.length} selected</b>
          <button
            type="button"
            className="btn p sm"
            disabled={!!selectionBlocked}
            title={selectionBlocked ?? undefined}
            onClick={() => setRequesting(true)}
          >
            Request AI Fix
          </button>
          {allOpen && (
            <button type="button" className="btn sm" disabled={busy} onClick={() => changeStatus(chosen.map((i) => i.id), 'IGNORED')}>
              Ignore Selected
            </button>
          )}
          {allIgnored && (
            <button type="button" className="btn sm" disabled={busy} onClick={() => changeStatus(chosen.map((i) => i.id), 'OPEN')}>
              Reopen Selected
            </button>
          )}
          <span style={{ flex: 1 }} />
          {aiFixes && !hasProvider ? (
            <span className="help" style={{ margin: 0 }}>
              <Link to="/settings/ai-providers">Add an API key in Profile and Settings to use AI fixes</Link>
            </span>
          ) : (
            selectionBlocked && (
              <span className="help" style={{ margin: 0 }}>
                {selectionBlocked}
              </span>
            )
          )}
        </div>
      )}

      {items.length === 0 ? (
        <div className="card empty" style={{ textAlign: 'center' }}>
          <p className="muted">{page.total ? 'No findings match these filters.' : 'This scan reported no findings.'}</p>
        </div>
      ) : (
        <div className="tw" style={{ overflowX: 'auto' }}>
          <table>
            <thead>
              <tr>
                <th style={{ width: 36 }}>
                  <input
                    type="checkbox"
                    aria-label="Select all shown findings"
                    checked={allShownSelected}
                    onChange={() => setSelected(allShownSelected ? new Set() : new Set(items.map((i) => i.id)))}
                  />
                </th>
                {COLUMNS.map((c) => (
                  <th
                    key={c.key}
                    className="sortable"
                    aria-sort={filters.sort === c.key ? (filters.order === 'desc' ? 'descending' : 'ascending') : 'none'}
                  >
                    <button type="button" onClick={() => sortBy(c.key)}>
                      {c.label} {filters.sort === c.key ? (filters.order === 'desc' ? '↑' : '↓') : <span className="muted">▲▼</span>}
                    </button>
                  </th>
                ))}
                <th />
              </tr>
            </thead>
            <tbody>
              {items.map((f) => {
                const [label, cls] = STATUS_TEXT[f.status]
                return (
                  <tr key={f.id} className={`clickable${openId === f.id ? ' current' : ''}`} onClick={() => setOpenId(f.id)}>
                    <td onClick={(e) => e.stopPropagation()}>
                      <input
                        type="checkbox"
                        aria-label={`Select ${f.rule_id} at ${location(f)}`}
                        checked={selected.has(f.id)}
                        onChange={() => toggle(f.id)}
                      />
                    </td>
                    <td>
                      <span className={`badge sev-${f.severity.toLowerCase()}`}>{f.severity}</span>
                    </td>
                    <td>{f.category}</td>
                    <td>
                      <div className="mono">{f.rule_id}</div>
                      <div className="small">{f.rule_name}</div>
                    </td>
                    <td className="mono" style={{ wordBreak: 'break-all' }}>
                      {location(f)}
                    </td>
                    <td style={{ whiteSpace: 'nowrap' }}>
                      {f.analysers.map((a) => (
                        <span key={a} className={`badge a-${a.toLowerCase()}`} style={{ marginRight: 4 }}>
                          {ANALYSER_SHORT[a]}
                        </span>
                      ))}
                    </td>
                    <td>
                      <span className={`badge nb ${cls}`}>{label}</span>
                    </td>
                    <td className="mono">{f.confidence != null ? f.confidence.toFixed(2) : '–'}</td>
                    <td onClick={(e) => e.stopPropagation()}>
                      {f.status === 'OPEN' && (
                        <button type="button" className="link small" disabled={busy} onClick={() => changeStatus([f.id], 'IGNORED')}>
                          Ignore
                        </button>
                      )}
                      {f.status === 'IGNORED' && (
                        <button type="button" className="link small" disabled={busy} onClick={() => changeStatus([f.id], 'OPEN')}>
                          Reopen
                        </button>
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
        Showing {page.count} of {page.total} findings in Scan #{page.scan.scan_number}.
      </p>

      {openId && (
        <FindingDrawer
          projectId={project.id}
          findingId={openId}
          scanNumber={page.scan.scan_number}
          onClose={() => setOpenId(null)}
          onStatus={(status) => changeStatus([openId], status)}
          busy={busy}
          version={reload}
          fixBlocked={fixBlocked}
          onRequestFix={() => requestDrawerFix(openId)}
        />
      )}
      {aiFixes && requesting && ai && (
        <RequestFixDialog
          projectId={project.id}
          findingIds={chosen.map((i) => i.id)}
          providers={ai.providers}
          defaultProvider={ai.default_provider}
          onClose={() => setRequesting(false)}
          onRequested={() => navigate(`/projects/${project.id}/fixes`)}
        />
      )}
    </div>
  )
}
