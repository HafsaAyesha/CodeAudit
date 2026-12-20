import { useEffect, useState } from 'react'
import { errorDetail } from '../../business/services/errors'
import type { Analyser, Project } from '../../business/entities/projects'
import { githubService } from '../../business/services/repositories'
import type { PullRequest, Scan, ScanOptions, StartScan } from '../../business/entities/scans'
import { scansService } from '../../business/services/scans'
import { formatDate } from './format'
import { ANALYSER_SHORT, isVisibleAnalyser } from './scanLabels'
import { Alert } from './Alert'
import { Loading } from './Loading'

type Props = { project: Project; onClose: () => void; onStarted: (scan: Scan) => void }

/** MK6.2: choose the scan type and analysis modules, then start the scan (FR6.9 to FR6.14). */
export default function StartScanDialog({ project, onClose, onStarted }: Props) {
  const [options, setOptions] = useState<ScanOptions | null>(null)
  const [selected, setSelected] = useState<Analyser[]>([])
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [type, setType] = useState<'FULL' | 'DIFF_AWARE'>('FULL')
  const [mode, setMode] = useState<'PULL_REQUEST' | 'REVISIONS'>('PULL_REQUEST')
  const [pulls, setPulls] = useState<PullRequest[] | null>(null)
  const [pullsError, setPullsError] = useState<string | null>(null)
  const [pr, setPr] = useState<number | null>(null)
  const [branches, setBranches] = useState<string[] | null>(null)
  const [branchesError, setBranchesError] = useState<string | null>(null)
  const [base, setBase] = useState(project.branch ?? '')
  const [head, setHead] = useState('')

  useEffect(() => {
    scansService
      .options(project.id)
      .then((o) => {
        setOptions(o)
        // E6.5: every enabled analyser that can run here is ticked; hidden analysers are never sent.
        setSelected(o.analysers.filter((a) => a.enabled && a.available && isVisibleAnalyser(a.id)).map((a) => a.id))
      })
      .catch((err) => setError(errorDetail(err).message))
  }, [project.id])

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && onClose()
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [onClose])

  // E6.6: load the open Pull Requests when Diff-aware is chosen (again after Refresh).
  useEffect(() => {
    if (type !== 'DIFF_AWARE' || pulls !== null || pullsError) return
    scansService
      .pullRequests(project.id)
      .then((p) => {
        setPulls(p)
        setPr(p.length ? p[0].number : null)
      })
      .catch((err) => setPullsError(errorDetail(err).message))
  }, [type, pulls, pullsError, project.id])

  // FR6.12: the repository's branches, offered as Base and Head in Revisions mode.
  useEffect(() => {
    if (type !== 'DIFF_AWARE' || branches !== null || branchesError || !project.github_repo_full_name) return
    githubService
      .branches(project.github_repo_full_name)
      .then((b) => {
        setBranches(b)
        // Head starts on the first other branch, so the two lists show a comparison at once.
        setHead((h) => h || (b.find((x) => x !== base.trim()) ?? ''))
      })
      .catch((err) => setBranchesError(errorDetail(err).message))
  }, [type, branches, branchesError, base, project.github_repo_full_name])

  function refreshPulls() {
    setPulls(null)
    setPullsError(null)
  }

  const shown = options?.analysers.filter((a) => a.enabled && isVisibleAnalyser(a.id)) ?? []
  const none = options !== null && selected.length === 0
  const sameRevs = type === 'DIFF_AWARE' && mode === 'REVISIONS' && !!base.trim() && base.trim() === head.trim()
  const diffIncomplete =
    type === 'DIFF_AWARE' && (mode === 'PULL_REQUEST' ? pr === null : !base.trim() || !head.trim() || sameRevs)

  function toggle(id: Analyser) {
    setSelected((s) => (s.includes(id) ? s.filter((x) => x !== id) : [...s, id]))
  }

  async function start() {
    setBusy(true)
    setError(null)
    try {
      const body: StartScan =
        type === 'FULL'
          ? { scan_type: 'FULL', analysers: selected }
          : mode === 'PULL_REQUEST'
            ? { scan_type: 'DIFF_AWARE', analysers: selected, diff_mode: 'PULL_REQUEST', pr_number: pr! }
            : { scan_type: 'DIFF_AWARE', analysers: selected, diff_mode: 'REVISIONS', base: base.trim(), head: head.trim() }
      onStarted(await scansService.start(project.id, body))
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
          {!options && !error && <Loading className="inline" />}
          {options && (
            <>
              <div className="row" style={{ alignItems: 'flex-start', gap: 24 }}>
                <div>
                  <label className="l">Scan type</label>
                  <div className="seg" role="group" aria-label="Scan type">
                    <button type="button" className={type === 'FULL' ? 'on' : ''} aria-pressed={type === 'FULL'} onClick={() => setType('FULL')}>
                      Full
                    </button>
                    {project.source_type === 'GITHUB' && (
                      <button
                        type="button"
                        className={type === 'DIFF_AWARE' ? 'on' : ''}
                        aria-pressed={type === 'DIFF_AWARE'}
                        disabled={!options.diff_aware_supported}
                        onClick={() => setType('DIFF_AWARE')}
                      >
                        Diff-aware
                      </button>
                    )}
                  </div>
                </div>
                {type === 'FULL' && (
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
                )}
              </div>
              {project.source_type === 'LOCAL' && (
                <p className="help" style={{ marginTop: -8, marginBottom: 16 }}>
                  Diff-aware scans and PR comments are available for GitHub projects only.
                </p>
              )}

              {type === 'DIFF_AWARE' && (
                <>
                  <label className="l">Compare by</label>
                  <div className="row" style={{ gap: 20, marginBottom: 12 }}>
                    <label className="row choice">
                      <input type="radio" name="diff-mode" checked={mode === 'PULL_REQUEST'} onChange={() => setMode('PULL_REQUEST')} />
                      Pull Request
                    </label>
                    <label className="row choice">
                      <input type="radio" name="diff-mode" checked={mode === 'REVISIONS'} onChange={() => setMode('REVISIONS')} />
                      Revisions
                    </label>
                  </div>
                  {mode === 'PULL_REQUEST' ? (
                    <div style={{ marginBottom: 16 }}>
                      <label className="l" htmlFor="pr-select">
                        Pull Request
                      </label>
                      {pullsError && <p className="err-t">{pullsError}</p>}
                      {!pulls && !pullsError && <p className="muted">Loading Pull Requests…</p>}
                      {pulls && pulls.length === 0 && (
                        <>
                          <p className="muted" style={{ margin: 0 }}>
                            No open Pull Requests into <span className="mono">{project.branch}</span>
                          </p>
                          <p className="help">
                            Open a Pull Request on GitHub with base <span className="mono">{project.branch}</span> and refresh, or
                            compare two branches with Revisions.
                          </p>
                        </>
                      )}
                      {pulls && pulls.length > 0 && (
                        <select id="pr-select" className="in" value={pr ?? ''} onChange={(e) => setPr(Number(e.target.value))}>
                          {pulls.map((p) => (
                            <option key={p.number} value={p.number}>
                              #{p.number} {p.title} ({p.head_ref} → {p.base_ref})
                            </option>
                          ))}
                        </select>
                      )}
                      {(pulls || pullsError) && (
                        <button type="button" className="btn sm" style={{ marginTop: 8 }} onClick={refreshPulls}>
                          Refresh
                        </button>
                      )}
                    </div>
                  ) : (
                    <div style={{ marginBottom: 16 }}>
                      {!branches && !branchesError && <p className="muted">Loading branches…</p>}
                      {branchesError && <p className="err-t">Branches could not be loaded: {branchesError}</p>}
                      {(branches || branchesError) && (
                        <div className="grid2">
                          <RevisionField id="base-ref" label="Base" value={base} onChange={setBase} branches={branches ?? []} />
                          <RevisionField id="head-ref" label="Head" value={head} onChange={setHead} branches={branches ?? []} />
                        </div>
                      )}
                      {sameRevs && <p className="err-t">Base and head must be different.</p>}
                    </div>
                  )}
                </>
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
                <div hidden>
                  <Alert kind="info">Only module dependency cycles will be checked.</Alert>
                </div>
              )}
              {type === 'DIFF_AWARE' && mode === 'PULL_REQUEST' && options.pr_comments_enabled && (
                <Alert kind="info">PR comments will be posted for this Pull Request.</Alert>
              )}
              {type === 'DIFF_AWARE' && mode === 'PULL_REQUEST' && !options.pr_comments_enabled && (
                <p className="help">
                  PR comments are off. Turn them on in Project settings, Exclusions and PR Comments.
                </p>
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
            disabled={!options || none || busy || options.active_scan || diffIncomplete}
            onClick={start}
          >
            {busy ? 'Starting…' : 'Start Scan'}
          </button>
        </div>
      </div>
    </div>
  )
}

const COMMIT = '\u0000commit'

type RevisionProps = { id: string; label: string; value: string; onChange: (v: string) => void; branches: string[] }

/** FR6.12: a branch from the repository, or a commit SHA typed in. Without branches, a text box. */
function RevisionField({ id, label, value, onChange, branches }: RevisionProps) {
  const [typed, setTyped] = useState(!!value && !branches.includes(value))
  if (!branches.length)
    return (
      <div>
        <label className="l small" htmlFor={id}>
          {label}
        </label>
        <input id={id} className="in mono" value={value} onChange={(e) => onChange(e.target.value)} placeholder="Branch or commit" />
      </div>
    )
  return (
    <div>
      <label className="l small" htmlFor={id}>
        {label}
      </label>
      <select
        id={id}
        className="in mono"
        value={typed ? COMMIT : value}
        onChange={(e) => {
          const commit = e.target.value === COMMIT
          setTyped(commit)
          onChange(commit ? '' : e.target.value)
        }}
      >
        {!typed && !value && <option value="">Select a branch</option>}
        {branches.map((b) => (
          <option key={b} value={b}>
            {b}
          </option>
        ))}
        <option value={COMMIT}>Commit SHA…</option>
      </select>
      {typed && (
        <input
          aria-label={`${label} commit`}
          className="in mono"
          style={{ marginTop: 8 }}
          value={value}
          onChange={(e) => onChange(e.target.value)}
          placeholder="Commit SHA"
        />
      )}
    </div>
  )
}
