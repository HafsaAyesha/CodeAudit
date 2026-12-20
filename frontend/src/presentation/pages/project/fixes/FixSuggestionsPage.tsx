import { useCallback, useEffect, useState } from 'react'
import { Link, useNavigate } from 'react-router'
import type { FixListing, FixStatus, FixSuggestion } from '../../../../business/entities/ai'
import { fixesOverlap } from '../../../../business/rules/fixes'
import { fixesService, validationsService } from '../../../../business/services/ai'
import { errorDetail } from '../../../../business/services/errors'
import { Alert } from '../../../components/Alert'
import { sideBySide, type DiffCell } from '../../../../business/rules/diff'
import { useProject } from '../../../../business/hooks/project'
import { Loading } from '../../../components/Loading'

const POLL_MS = 3000
const STATUS: Record<FixStatus, [string, string]> = {
  GENERATING: ['Generating', 's-run'],
  READY: ['Ready', 's-ok'],
  FAILED: ['Failed', 's-fail'],
  REJECTED: ['Rejected', 's-ign'],
}

function Cell({ cell }: { cell: DiffCell }) {
  if (!cell)
    return (
      <div className="ln empty">
        <span className="n" />
        <span className="c"> </span>
      </div>
    )
  return (
    <div className={`ln${cell.kind === 'ctx' ? '' : ` ${cell.kind}`}`}>
      <span className="n">{cell.n}</span>
      <span className="c">{cell.text || ' '}</span>
    </div>
  )
}

/** FR9.4: the original and changed code side by side. */
export function FixDiff({ diff }: { diff: string }) {
  const rows = sideBySide(diff)
  return (
    <div className="fix-diff">
      {(['left', 'right'] as const).map((side) => (
        <div key={side}>
          <div className="pane-h">{side === 'left' ? 'Original' : 'Suggested fix'}</div>
          <div className="code" aria-label={side === 'left' ? 'Original code' : 'Suggested code'}>
            {rows.map((r, i) =>
              'gap' in r ? (
                <div key={i} className="ln gap">
                  ⋯
                </div>
              ) : (
                <Cell key={i} cell={r[side]} />
              ),
            )}
          </div>
        </div>
      ))}
    </div>
  )
}

function FixCard({
  s,
  busy,
  selected,
  selectable,
  blocked,
  onToggle,
  onRegenerate,
  onReject,
}: {
  s: FixSuggestion
  busy: boolean
  selected: boolean
  selectable: boolean
  blocked: string | null
  onToggle: () => void
  onRegenerate: () => void
  onReject: () => void
}) {
  const f = s.finding
  const [label, cls] = s.delivered ? ['Delivered', 's-fixed'] : STATUS[s.status]
  return (
    <div className="card fix-card" aria-label={`Fix for ${f.rule_name}`}>
      <div className="row" style={{ marginBottom: 12, flexWrap: 'wrap' }}>
        <input
          type="checkbox"
          aria-label={`Select fix for ${f.rule_id} at ${f.file_path}:${f.line_start ?? ''}`}
          checked={selected}
          disabled={!selectable}
          onChange={onToggle}
        />
        <span className={`badge sev-${f.severity.toLowerCase()}`}>{f.severity}</span>
        <span className="mono">{f.rule_id}</span>
        <b>{f.rule_name}</b>
        <span className="mono muted small">
          {f.file_path}
          {f.line_start ? `:${f.line_start}` : ''}
        </span>
        <span style={{ flex: 1 }} />
        {s.verdict && !s.delivered && (
          <span className={`badge nb ${s.verdict === 'PASSED' ? 's-ok' : 's-fail'}`}>
            {s.verdict === 'PASSED' ? 'Passed' : 'Validation failed'}
          </span>
        )}
        <span className={`badge nb ${cls}`}>{label}</span>
      </div>

      {s.status === 'GENERATING' && (
        <div className="skeleton" aria-label="Generating">
          <div style={{ width: '70%' }} />
          <div style={{ width: '45%' }} />
          <div style={{ width: '85%' }} />
          <div style={{ width: '60%' }} />
        </div>
      )}

      {(s.status === 'READY' || s.status === 'REJECTED') && s.diff && (
        <>
          <div style={s.status === 'REJECTED' ? { opacity: 0.6 } : undefined}>
            <FixDiff diff={s.diff} />
          </div>
          <div className="row" style={{ marginTop: 12, alignItems: 'flex-start' }}>
            <div style={{ flex: 1 }}>
              <div className="b small">Why this fix</div>
              <div className="muted small">{s.explanation}</div>
            </div>
            {s.status === 'READY' && !s.delivered && (
              <button type="button" className="btn d sm" disabled={busy} onClick={onReject}>
                Reject
              </button>
            )}
            {!s.delivered && (
              <button type="button" className="btn sm" disabled={busy} onClick={onRegenerate}>
                Request New Fix
              </button>
            )}
          </div>
          {blocked && <div className="err-t">{blocked}</div>}
        </>
      )}

      {s.status === 'FAILED' && (
        <>
          <div className="errbox" style={{ justifyContent: 'space-between', alignItems: 'center' }}>
            <span>{s.failure_reason}</span>
            <button type="button" className="btn sm" disabled={busy} onClick={onRegenerate}>
              Retry
            </button>
          </div>
          {(s.failure_kind === 'KEY_INVALID' || s.failure_kind === 'QUOTA') && (
            <div className="help" style={{ marginTop: 8 }}>
              <Link to="/settings/ai-providers">Update your {s.provider_label} key in Profile and Settings</Link>
            </div>
          )}
        </>
      )}
    </div>
  )
}

/** MK9.1: AI fix suggestions for the latest scan's findings (FR9.1 to FR9.6). */
export default function FixSuggestionsPage() {
  const { project } = useProject()
  const [data, setData] = useState<FixListing | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [busyId, setBusyId] = useState<number | null>(null)
  const [selected, setSelected] = useState<Set<number>>(new Set())
  const [blocked, setBlocked] = useState<{ id: number; message: string } | null>(null)
  const [validating, setValidating] = useState(false)
  const navigate = useNavigate()

  const load = useCallback(
    () =>
      fixesService
        .list(project.id)
        .then((d) => {
          setData(d)
          setError(null)
        })
        .catch((err) => setError(errorDetail(err).message)),
    [project.id],
  )

  useEffect(() => {
    load()
  }, [load])

  const generating = data?.items.some((s) => s.status === 'GENERATING') ?? false
  useEffect(() => {
    if (!generating) return
    const t = window.setInterval(load, POLL_MS)
    return () => window.clearInterval(t)
  }, [generating, load])

  async function act(s: FixSuggestion, action: 'regenerate' | 'reject') {
    setBusyId(s.id)
    setError(null)
    try {
      const updated = action === 'reject' ? await fixesService.reject(project.id, s.id) : await fixesService.regenerate(project.id, s.id)
      setData((d) => d && { ...d, items: d.items.map((i) => (i.id === updated.id ? updated : i)) })
    } catch (err) {
      setError(errorDetail(err).message)
    } finally {
      setBusyId(null)
    }
  }

  const items = data?.items ?? []
  const selectable = (s: FixSuggestion) => s.status === 'READY' && !s.delivered
  const chosen = items.filter((s) => selected.has(s.id) && selectable(s))

  function toggle(s: FixSuggestion) {
    setBlocked(null)
    if (selected.has(s.id)) {
      setSelected((sel) => new Set([...sel].filter((i) => i !== s.id)))
      return
    }
    if (chosen.some((c) => fixesOverlap(c, s))) {
      setBlocked({ id: s.id, message: 'These fixes change the same lines.' })
      return
    }
    setSelected((sel) => new Set([...sel, s.id]))
  }

  async function validateSelected() {
    setValidating(true)
    setError(null)
    try {
      await validationsService.start(project.id, chosen.map((s) => s.id))
      navigate(`/projects/${project.id}/fixes/validation`)
    } catch (err) {
      setError(errorDetail(err).message)
      setValidating(false)
    }
  }

  const providers = [...new Map((data?.items ?? []).map((s) => [s.provider, s])).values()]

  return (
    <div className="content">
      <div className="row" style={{ marginBottom: 16 }}>
        <h1 style={{ margin: 0 }}>AI Fixes</h1>
        <span style={{ flex: 1 }} />
        <span className="row small" style={{ gap: 6 }}>
          <span className="badge nb s-ok">1</span>
          <b>Fix Suggestions</b>
          <span className="muted">—</span>
          <span className="badge nb st-off">2</span>
          <span className="muted">Validation and Delivery</span>
        </span>
      </div>
      {error && <Alert kind="error">{error}</Alert>}
      {!data && !error && <Loading />}
      {data && !data.scan_is_current && data.items.length > 0 && (
        <Alert kind="info">A new version was uploaded. Scan it to request fixes for the current code.</Alert>
      )}
      {providers.map((s) => (
        <div className="info" style={{ marginBottom: 16 }} key={s.provider}>
          <div className="row" style={{ marginBottom: 4 }}>
            <b>What is sent to {s.provider_label}</b>
            <span className="chip" style={{ paddingRight: 10 }}>
              {s.provider_label} · {s.model}
            </span>
          </div>
          Only each finding's evidence and the code around it are sent to {s.provider_label}. Your whole repository is
          never sent.
        </div>
      ))}
      {data && data.items.length === 0 && (
        <div className="card empty" style={{ textAlign: 'center' }}>
          <p className="muted">
            No AI fixes yet. Select Open findings on the{' '}
            <Link to={`/projects/${project.id}/findings`}>Findings</Link> page and choose Request AI Fix.
          </p>
        </div>
      )}
      {data?.items.map((s) => (
        <FixCard
          key={s.id}
          s={s}
          busy={busyId === s.id}
          selected={selected.has(s.id) && selectable(s)}
          selectable={selectable(s)}
          blocked={blocked?.id === s.id ? blocked.message : null}
          onToggle={() => toggle(s)}
          onRegenerate={() => act(s, 'regenerate')}
          onReject={() => act(s, 'reject')}
        />
      ))}
      {data && data.items.length > 0 && (
        <>
          <div className="row" style={{ borderTop: '1px solid var(--border)', padding: '14px 0', marginTop: 6 }}>
            <b>
              {chosen.length} fix{chosen.length === 1 ? '' : 'es'} selected
            </b>
            <span style={{ flex: 1 }} />
            <Link to={`/projects/${project.id}/fixes/validation`} className="small">
              Latest validation
            </Link>
            <button type="button" className="btn p" disabled={chosen.length === 0 || validating} onClick={validateSelected}>
              {validating ? 'Starting…' : 'Validate Selected'}
            </button>
          </div>
          <p className="help">Suggestions do not change your repository until they are approved and delivered.</p>
        </>
      )}
    </div>
  )
}
