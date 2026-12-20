import { useCallback, useEffect, useState } from 'react'
import { Link } from 'react-router'
import type { Delivery, DeliverySummary, Validation, ValidationState } from '../../../../business/entities/ai'
import { validationsService } from '../../../../business/services/ai'
import { errorDetail } from '../../../../business/services/errors'
import { downloadBlob } from '../../../components/download'
import { Alert } from '../../../components/Alert'
import { useProject } from '../../../../business/hooks/project'
import { Loading } from '../../../components/Loading'

const POLL_MS = 3000
const STEPS = [
  { stage: 'PREPARING', label: 'Preparing' },
  { stage: 'APPLYING', label: 'Applying fixes' },
  { stage: 'ANALYSING', label: 'Re-running CodeAudit analysis checks' },
  { stage: 'DONE', label: 'Done' },
] as const

function Stepper({ v }: { v: Validation }) {
  const found = STEPS.findIndex((s) => s.stage === v.current_stage)
  const at = v.status === 'COMPLETED' ? STEPS.length : v.status === 'QUEUED' ? 0 : Math.max(0, found)
  const failed = v.status === 'FAILED'
  return (
    <div className="stepper" aria-label="Validation progress">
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

function Results({ v, onApproved }: { v: Validation; onApproved: (s: ValidationState) => void }) {
  const { project } = useProject()
  const [picked, setPicked] = useState<Set<number>>(
    () => new Set(v.fixes.filter((f) => f.approved && !f.delivered).map((f) => f.fix_id)),
  )
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const done = v.status === 'COMPLETED'
  // A fix delivered since it was picked is not approved again.
  const pending = [...picked].filter((id) => !v.fixes.find((f) => f.fix_id === id)?.delivered)

  async function approve() {
    setBusy(true)
    setError(null)
    try {
      const r = await validationsService.approve(project.id, v.id, pending)
      onApproved({ validation: r.validation, delivery_summary: r.delivery_summary, last_delivery: null })
    } catch (err) {
      setError(errorDetail(err).message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <>
      <div className="tw" style={{ marginTop: 16 }}>
        <table>
          <thead>
            <tr>
              <th>Fix</th>
              <th>Target finding resolved</th>
              <th>New findings</th>
              <th>Verdict</th>
              <th>Approve</th>
            </tr>
          </thead>
          <tbody>
            {v.fixes.map((f) => {
              const passed = f.verdict === 'PASSED'
              return (
                <tr key={f.fix_id}>
                  <td>
                    <span className="mono">{f.rule_id}</span> {f.rule_name}
                    <div className="mono muted small">
                      {f.file}
                      {f.line ? `:${f.line}` : ''}
                    </div>
                  </td>
                  <td>{f.target_resolved == null ? '—' : f.target_resolved ? 'Yes' : 'No'}</td>
                  <td>
                    {f.verdict ? f.new_findings.length : '—'}
                    {f.new_findings.map((n, i) => (
                      <div key={i} className="mono small muted">
                        {n.rule_id} in {n.file.split('/').pop()}:{n.line}
                      </div>
                    ))}
                  </td>
                  <td>
                    {f.verdict && (
                      <span className={`badge nb ${passed ? 's-ok' : 's-fail'}`}>
                        {passed ? 'Passed' : 'Validation failed'}
                      </span>
                    )}
                    {!passed && f.verdict_reason && <div className="err-t">{f.verdict_reason}</div>}
                  </td>
                  <td>
                    {f.delivered ? (
                      <span className="small muted">Delivered</span>
                    ) : (
                      <input
                        type="checkbox"
                        aria-label={`Approve fix for ${f.rule_id}`}
                        disabled={!done || !passed}
                        checked={picked.has(f.fix_id)}
                        onChange={() =>
                          setPicked((p) => {
                            const next = new Set(p)
                            if (next.has(f.fix_id)) next.delete(f.fix_id)
                            else next.add(f.fix_id)
                            return next
                          })
                        }
                      />
                    )}
                  </td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
      <p className="help">
        Passing means the checks no longer report the issue and find no new issues in the changed code. It does not
        prove the fix is functionally correct.
      </p>
      {error && <Alert kind="error">{error}</Alert>}
      {done && (
        <div className="row" style={{ marginTop: 12 }}>
          <button type="button" className="btn p" disabled={busy || pending.length === 0} onClick={approve}>
            Approve Selected Fixes ({pending.length})
          </button>
          <span className="help" style={{ margin: 0 }}>
            The delivery card appears after approval.
          </span>
        </div>
      )}
    </>
  )
}

function FileList({ summary }: { summary: DeliverySummary }) {
  return (
    <>
      <div className="small b muted" style={{ marginBottom: 6 }}>
        APPROVED FIXES ({summary.fix_ids.length})
      </div>
      {summary.files.map((f) => (
        <div key={f.file} className="row small" style={{ marginBottom: 4 }}>
          <span className="mono">{f.file}</span>
          <span style={{ color: 'var(--success-fg)' }}>+{f.added}</span>
          <span style={{ color: 'var(--danger)' }}>−{f.removed}</span>
        </div>
      ))}
    </>
  )
}

function PullRequestCard({ summary, onDelivered }: { summary: DeliverySummary; onDelivered: (d: Delivery) => void }) {
  const { project } = useProject()
  const [branch, setBranch] = useState(summary.branch_name ?? '')
  const [title, setTitle] = useState(summary.pr_title ?? '')
  const [exists, setExists] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  // E9.14: check the branch name shortly after the user stops typing.
  useEffect(() => {
    const name = branch.trim()
    if (!name) return
    let cancelled = false
    const t = window.setTimeout(() => {
      validationsService
        .branchExists(project.id, name)
        .then((e) => !cancelled && setExists(e))
        .catch(() => !cancelled && setExists(false))
    }, 400)
    return () => {
      cancelled = true
      window.clearTimeout(t)
    }
  }, [branch, project.id])

  async function create() {
    setBusy(true)
    setError(null)
    try {
      onDelivered(await validationsService.createPullRequest(project.id, branch.trim(), title.trim()))
    } catch (err) {
      const d = errorDetail(err)
      if (d.code === 'branch_exists') setExists(true)
      setError(d.message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="card" style={{ marginTop: 16 }}>
      <h3>Deliver as a Pull Request</h3>
      <FileList summary={summary} />
      <div className="grid2" style={{ marginTop: 12 }}>
        <div>
          <label className="l" htmlFor="pr-branch">
            New branch
          </label>
          <input
            id="pr-branch"
            className={`in mono${exists ? ' err' : ''}`}
            value={branch}
            onChange={(e) => {
              setBranch(e.target.value)
              setExists(false)
            }}
          />
          {exists && <div className="err-t">Branch already exists.</div>}
        </div>
        <div>
          <label className="l" htmlFor="pr-target">
            Target branch
          </label>
          <div className="in mono" id="pr-target">
            {summary.target_branch} <span className="muted small" style={{ marginLeft: 8 }}>read-only</span>
          </div>
        </div>
      </div>
      <div style={{ marginTop: 12 }}>
        <label className="l" htmlFor="pr-title">
          Pull Request title
        </label>
        <input id="pr-title" className="in" value={title} maxLength={255} onChange={(e) => setTitle(e.target.value)} />
      </div>
      <p className="help">
        Committed to a new branch created from commit {summary.revision?.slice(0, 7)}. CodeAudit never pushes to an
        existing branch.
      </p>
      {error && !exists && (
        <div className="errbox" style={{ justifyContent: 'space-between', alignItems: 'center', marginBottom: 12 }}>
          <span>{error}</span>
          <button type="button" className="btn sm" onClick={create} disabled={busy}>
            Retry
          </button>
        </div>
      )}
      <button type="button" className="btn p" disabled={busy || exists || !branch.trim() || !title.trim()} onClick={create}>
        {busy ? 'Creating…' : 'Create Pull Request'}
      </button>
    </div>
  )
}

function PatchCard({
  summary,
  onDelivered,
}: {
  summary: DeliverySummary
  onDelivered: (d: Delivery) => void
}) {
  const { project } = useProject()
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  async function download() {
    setBusy(true)
    setError(null)
    try {
      const d = await validationsService.createPatch(project.id)
      const { blob, name } = await validationsService.downloadPatch(project.id, d.id)
      downloadBlob(blob, name)
      onDelivered(d)
    } catch (err) {
      setError(errorDetail(err).message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="card" style={{ marginTop: 16 }}>
      <h3>Deliver as a patch</h3>
      <FileList summary={summary} />
      {error && <Alert kind="error">{error}</Alert>}
      <button type="button" className="btn p" style={{ marginTop: 12 }} disabled={busy} onClick={download}>
        {busy ? 'Preparing…' : 'Download Patch'}
      </button>
      <div className="mono small muted" style={{ marginTop: 6 }}>
        {summary.file_name}
      </div>
    </div>
  )
}

function Delivered({ d, fileName }: { d: Delivery; fileName?: string }) {
  const { project } = useProject()
  const [error, setError] = useState<string | null>(null)
  if (d.type === 'PULL_REQUEST')
    return (
      <div className="card" style={{ marginTop: 16 }}>
        <div className="row">
          <b>Pull Request #{d.pr_number} created</b>
          <span style={{ flex: 1 }} />
          {d.pr_url && (
            <a href={d.pr_url} target="_blank" rel="noreferrer">
              Open on GitHub ↗
            </a>
          )}
        </div>
        <p className="help">
          The findings stay Open until a later scan no longer reports them.{' '}
          <Link to={`/projects/${project.id}/findings`}>Back to Findings</Link>
        </p>
      </div>
    )
  async function again() {
    try {
      const { blob, name } = await validationsService.downloadPatch(project.id, d.id)
      downloadBlob(blob, name)
    } catch (err) {
      setError(errorDetail(err).message)
    }
  }
  const name = fileName ?? 'the downloaded .patch file'
  return (
    <div className="card" style={{ marginTop: 16 }}>
      <div className="row">
        <b>Patch downloaded</b>
        <span style={{ flex: 1 }} />
        <button type="button" className="btn sm" onClick={again}>
          Download again
        </button>
      </div>
      {error && <Alert kind="error">{error}</Alert>}
      <div className="small b muted" style={{ margin: '12px 0 6px' }}>
        HOW TO APPLY
      </div>
      <div className="code" style={{ padding: 10 }} aria-label="How to apply">
        <div className="ln">
          <span className="c">cd {project.local_repository_name ?? project.name}</span>
        </div>
        <div className="ln">
          <span className="c">git apply {name}</span>
        </div>
      </div>
      <p className="help">
        Unified diff against v{project.local_version}. Without git, use: patch -p1 &lt; {name}. CodeAudit never
        changes your local files. The findings stay Open until a later scan no longer reports them.
      </p>
    </div>
  )
}

/** MK9.2: validation progress and results, approval and delivery (FR9.8 to FR9.19). */
export default function ValidationPage() {
  const { project } = useProject()
  const [state, setState] = useState<ValidationState | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [patchName, setPatchName] = useState<string | undefined>()

  const load = useCallback(
    () =>
      validationsService
        .latest(project.id)
        .then((s) => {
          setState(s)
          setError(null)
        })
        .catch((err) => setError(errorDetail(err).message)),
    [project.id],
  )
  useEffect(() => {
    load()
  }, [load])

  const v = state?.validation
  const running = v?.status === 'QUEUED' || v?.status === 'RUNNING'
  useEffect(() => {
    if (!running) return
    const t = window.setInterval(load, POLL_MS)
    return () => window.clearInterval(t)
  }, [running, load])

  const summary = state?.delivery_summary
  const ready = summary && summary.fix_ids.length > 0

  return (
    <div className="content">
      <div className="row" style={{ marginBottom: 16 }}>
        <h1 style={{ margin: 0 }}>AI Fixes</h1>
        <span style={{ flex: 1 }} />
        <span className="row small" style={{ gap: 6 }}>
          <span className="badge nb s-ok">✓</span>
          <Link to={`/projects/${project.id}/fixes`}>Fix Suggestions</Link>
          <span className="muted">—</span>
          <span className="badge nb s-ok">2</span>
          <b>Validation and Delivery</b>
        </span>
      </div>
      {error && <Alert kind="error">{error}</Alert>}
      {!state && !error && <Loading />}
      {state && !v && (
        <div className="card empty" style={{ textAlign: 'center' }}>
          <p className="muted">
            No validation yet. Select ready fixes on <Link to={`/projects/${project.id}/fixes`}>Fix Suggestions</Link> and
            choose Validate Selected.
          </p>
        </div>
      )}
      {v && (
        <div className="card">
          <h3>Validation</h3>
          <Stepper v={v} />
          <p className="help" style={{ textAlign: 'center' }}>
            No repository code or tests are executed.
          </p>
          {v.status === 'FAILED' && (
            <Alert kind="error">Validation Failed: {v.failure_reason}</Alert>
          )}
          {(v.status === 'COMPLETED' || v.status === 'FAILED') && (
            <Results key={`${v.id}-${v.status}`} v={v} onApproved={(s) => setState({ ...s, last_delivery: state?.last_delivery ?? null })} />
          )}
        </div>
      )}
      {ready && project.source_type === 'GITHUB' && (
        <PullRequestCard
          summary={summary}
          onDelivered={(d) => {
            setState((s) => s && { ...s, delivery_summary: null, last_delivery: d })
            load()
          }}
        />
      )}
      {ready && project.source_type === 'LOCAL' && (
        <PatchCard
          summary={summary}
          onDelivered={(d) => {
            setPatchName(summary.file_name)
            setState((s) => s && { ...s, delivery_summary: null, last_delivery: d })
            load()
          }}
        />
      )}
      {!ready && state?.last_delivery && <Delivered d={state.last_delivery} fileName={patchName ?? summary?.file_name} />}
    </div>
  )
}
