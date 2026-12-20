import { Fragment, useEffect, useMemo, useRef, useState, type DragEvent, type FormEvent } from 'react'
import { Link } from 'react-router'
import { errorDetail } from '../../../business/services/errors'
import type { LocalRepo } from '../../../business/entities/repositories'
import { localReposService } from '../../../business/services/repositories'
import { Alert } from '../../components/Alert'
import { ConfirmButton } from '../../components/ConfirmButton'
import { Field } from '../../components/Field'
import { MAX_UPLOAD_BYTES, formatBytes, formatDate, usedBy } from '../../components/format'
import { Loading } from '../../components/Loading'

/** Client-side checks before upload (E3.19); the server re-checks everything. */
function precheck(file: File | null): string | null {
  if (!file) return null
  if (!file.name.toLowerCase().endsWith('.zip')) return 'Only .zip files are accepted.'
  if (file.size > MAX_UPLOAD_BYTES) return 'This archive is larger than 50 MB.'
  return null
}

function ProgressBar({ fraction, total }: { fraction: number; total: number }) {
  const pct = Math.round(fraction * 100)
  return (
    <div className="progress" role="progressbar" aria-valuenow={pct} aria-valuemin={0} aria-valuemax={100}>
      <div className="row small muted" style={{ justifyContent: 'space-between' }}>
        <span>Uploading…</span>
        <span>
          {formatBytes(total * fraction)} of {formatBytes(total)} · {pct}%
        </span>
      </div>
      <div className="bar">
        <div style={{ width: `${pct}%` }} />
      </div>
    </div>
  )
}

function UploadCard({ onUploaded }: { onUploaded: (r: LocalRepo) => void }) {
  const [file, setFile] = useState<File | null>(null)
  const [name, setName] = useState('')
  const [progress, setProgress] = useState<number | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [nameError, setNameError] = useState<string | undefined>()
  const [done, setDone] = useState(false)
  const input = useRef<HTMLInputElement>(null)
  const fileProblem = precheck(file)

  function pick(f: File | null) {
    setFile(f)
    setError(null)
    setDone(false)
    if (f && !name) setName(f.name.replace(/\.zip$/i, '').slice(0, 100))
  }

  function onDrop(e: DragEvent) {
    e.preventDefault()
    pick(e.dataTransfer.files[0] ?? null)
  }

  async function onSubmit(e: FormEvent) {
    e.preventDefault()
    if (!file || fileProblem) return
    setError(null)
    setNameError(undefined)
    setProgress(0)
    try {
      const repo = await localReposService.upload(name.trim(), file, setProgress)
      onUploaded(repo)
      setFile(null)
      setName('')
      setDone(true)
      if (input.current) input.current.value = ''
    } catch (err) {
      const detail = errorDetail(err)
      if (detail.fields?.name) setNameError(detail.fields.name)
      else setError(detail.message)
    } finally {
      setProgress(null)
    }
  }

  return (
    <form className="card" onSubmit={onSubmit}>
      <h3>Upload a repository</h3>
      {done && <Alert kind="success">Repository uploaded.</Alert>}
      <div className="drop" onDragOver={(e) => e.preventDefault()} onDrop={onDrop}>
        <svg className="drop-ico" viewBox="0 0 24 24" aria-hidden="true">
          <path d="M12 16V4M7 9l5-5 5 5M4 16v4h16v-4" />
        </svg>
        {file ? (
          <span>
            <b>{file.name}</b> · {formatBytes(file.size)}
          </span>
        ) : (
          <span>
            Drag a .zip file here or{' '}
            <button type="button" className="link" onClick={() => input.current?.click()}>
              Browse
            </button>
          </span>
        )}
        <input
          ref={input}
          type="file"
          accept=".zip,application/zip"
          hidden
          data-testid="zip-input"
          onChange={(e) => pick(e.target.files?.[0] ?? null)}
        />
        <div className="help">ZIP only, up to 50 MB extracted and 500 Python files, at least one .py file</div>
      </div>
      <div className="row" style={{ alignItems: 'flex-start' }}>
        <div style={{ flex: 1 }}>
          <Field label="Repository name" value={name} maxLength={100} onChange={(e) => setName(e.target.value)} error={nameError} />
        </div>
        <button className="btn p" type="submit" style={{ marginTop: 26 }} disabled={!file || !!fileProblem || !name.trim() || progress !== null}>
          Upload
        </button>
      </div>
      {progress !== null && file && <ProgressBar fraction={progress} total={file.size} />}
      {(error || fileProblem) && (
        <div className="err-t" role="alert">
          {error ?? fileProblem}
        </div>
      )}
    </form>
  )
}

function NewVersionButton({ repo, onUploaded }: { repo: LocalRepo; onUploaded: (r: LocalRepo) => void }) {
  const input = useRef<HTMLInputElement>(null)
  const [progress, setProgress] = useState<number | null>(null)
  const [error, setError] = useState<string | null>(null)

  async function onFile(file: File | undefined) {
    if (!file) return
    const problem = precheck(file)
    if (problem) {
      setError(problem)
      return
    }
    setError(null)
    setProgress(0)
    try {
      onUploaded(await localReposService.uploadVersion(repo.id, file, setProgress))
    } catch (err) {
      setError(errorDetail(err).message)
    } finally {
      setProgress(null)
      if (input.current) input.current.value = ''
    }
  }

  return (
    <>
      <button type="button" className="btn sm" onClick={() => input.current?.click()} disabled={progress !== null}>
        {progress !== null ? `Uploading ${Math.round(progress * 100)}%` : 'Upload New Version'}
      </button>
      <input ref={input} type="file" accept=".zip,application/zip" hidden onChange={(e) => onFile(e.target.files?.[0])} />
      {error && <span className="err-t">{error}</span>}
    </>
  )
}

/** MK3.3: local repositories, uploads and version history (FR3.16 to FR3.21). */
export default function LocalReposTab() {
  const [repos, setRepos] = useState<LocalRepo[] | null>(null)
  const [query, setQuery] = useState('')
  const [expanded, setExpanded] = useState<number | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    localReposService
      .list()
      .then(setRepos)
      .catch((err) => setError(errorDetail(err).message))
  }, [])

  const upsert = (repo: LocalRepo) =>
    setRepos((list) => [repo, ...(list ?? []).filter((r) => r.id !== repo.id)])

  async function remove(repo: LocalRepo) {
    try {
      await localReposService.remove(repo.id)
      setRepos((list) => (list ?? []).filter((r) => r.id !== repo.id))
    } catch (err) {
      setError(errorDetail(err).message)
    }
  }

  const filtered = useMemo(
    () => (repos ?? []).filter((r) => r.name.toLowerCase().includes(query.trim().toLowerCase())),
    [repos, query],
  )

  return (
    <div className="stack wide">
      <UploadCard onUploaded={upsert} />
      <div className="card">
        <div className="row" style={{ marginBottom: 12 }}>
          <h3 style={{ margin: 0 }}>Local repositories</h3>
          <span style={{ flex: 1 }} />
          <input
            className="in"
            style={{ width: 280 }}
            placeholder="Search repositories"
            aria-label="Search local repositories"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
          />
        </div>
        {error && <Alert kind="error">{error}</Alert>}
        {repos === null ? (
          <Loading />
        ) : filtered.length === 0 ? (
          <p className="muted">{repos.length ? 'No repositories found' : 'No local repositories yet.'}</p>
        ) : (
          <div className="tw scroll">
            <table className="nowrap">
              <thead>
                <tr>
                  <th>Name</th>
                  <th>Current version</th>
                  <th>Uploaded</th>
                  <th>Size</th>
                  <th>Python files</th>
                  <th>Linked project</th>
                  <th>Actions</th>
                </tr>
              </thead>
              <tbody>
                {filtered.map((r) => (
                  <Fragment key={r.id}>
                    <tr>
                      <td>
                        <button
                          type="button"
                          className="link b"
                          aria-expanded={expanded === r.id}
                          onClick={() => setExpanded(expanded === r.id ? null : r.id)}
                        >
                          <svg className={`chev${expanded === r.id ? ' open' : ''}`} viewBox="0 0 24 24" aria-hidden="true">
                            <path d="M9 6l6 6-6 6" />
                          </svg>
                          {r.name}
                        </button>
                      </td>
                      <td className="mono">v{r.latest_version}</td>
                      <td>{formatDate(r.current.uploaded_at)}</td>
                      <td>{formatBytes(r.current.archive_size_bytes)}</td>
                      <td>{r.current.python_file_count}</td>
                      <td className={r.linked_project ? '' : 'muted'}>{r.linked_project ?? 'Not linked'}</td>
                      <td className="actions">
                        <div className="row wrap" style={{ gap: 8 }}>
                          <NewVersionButton repo={r} onUploaded={upsert} />
                          {!r.linked_project && (
                            <Link className="btn sm" to={`/projects/new?source=local&local=${r.id}`}>
                              Create Project
                            </Link>
                          )}
                          {r.linked_project ? (
                            // E3.26: blocked, with the reason on hover (a disabled button shows no tooltip itself).
                            <span title="Delete the linked project first.">
                              <button type="button" className="btn sm" disabled aria-label="Delete (delete the linked project first)">
                                Delete
                              </button>
                            </span>
                          ) : (
                            <ConfirmButton
                              label="Delete"
                              question="Delete all versions?"
                              onConfirm={() => remove(r)}
                            />
                          )}
                        </div>
                      </td>
                    </tr>
                    {expanded === r.id && (
                      <tr className="sub">
                        <td colSpan={7}>
                          <div className="l">Version history</div>
                          <table className="inner">
                            <thead>
                              <tr>
                                <th>Version</th>
                                <th>Uploaded</th>
                                <th>Size</th>
                                <th>Used by</th>
                                <th />
                              </tr>
                            </thead>
                            <tbody>
                              {r.versions.map((v) => (
                                <tr key={v.version_number}>
                                  <td className="mono">v{v.version_number}</td>
                                  <td>{formatDate(v.uploaded_at)}</td>
                                  <td>{formatBytes(v.archive_size_bytes)}</td>
                                  <td className={v.scan_numbers.length ? '' : 'muted'}>{usedBy(v.scan_numbers)}</td>
                                  <td>
                                    {v.version_number === r.latest_version && <span className="badge nb s-ok">Current</span>}
                                  </td>
                                </tr>
                              ))}
                            </tbody>
                          </table>
                          <p className="help">Scans always use the current version. Only the current archive is stored.</p>
                        </td>
                      </tr>
                    )}
                  </Fragment>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  )
}
