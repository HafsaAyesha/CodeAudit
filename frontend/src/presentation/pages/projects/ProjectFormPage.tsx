import { useEffect, useState, type FormEvent } from 'react'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router'
import { errorDetail } from '../../../business/services/errors'
import type { Project } from '../../../business/entities/projects'
import { projectsService } from '../../../business/services/projects'
import type { GitHubConnection, GitHubRepo, LocalRepo } from '../../../business/entities/repositories'
import { githubService, localReposService } from '../../../business/services/repositories'
import { Alert } from '../../components/Alert'
import { Field } from '../../components/Field'
import { formatBytes } from '../../components/format'

type Source = 'GITHUB' | 'LOCAL'

/** MK4.2: create a project, or edit one (same form, source locked). FR4.5, FR4.7 to FR4.12. */
export default function ProjectFormPage() {
  const { projectId } = useParams()
  const editing = projectId !== undefined
  const [params] = useSearchParams()
  const navigate = useNavigate()

  const [existing, setExisting] = useState<Project | null>(null)
  const [name, setName] = useState('')
  const [source, setSource] = useState<Source>(params.get('source') === 'local' ? 'LOCAL' : 'GITHUB')
  const [conn, setConn] = useState<GitHubConnection | null>(null)
  const [repos, setRepos] = useState<GitHubRepo[]>([])
  const [repo, setRepo] = useState(params.get('repo') ?? '')
  const [branches, setBranches] = useState<string[]>([])
  const [branch, setBranch] = useState('')
  const [locals, setLocals] = useState<LocalRepo[]>([])
  const [localId, setLocalId] = useState(params.get('local') ?? '')
  const [fields, setFields] = useState<Record<string, string>>({})
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    if (editing) {
      projectsService
        .get(Number(projectId))
        .then((p) => {
          setExisting(p)
          setName(p.name)
          setSource(p.source_type)
          if (p.github_repo_full_name) setRepo(p.github_repo_full_name)
          if (p.branch) setBranch(p.branch)
        })
        .catch((err) => setError(errorDetail(err).message))
    }
    githubService.connection().then(setConn).catch(() => setConn(null))
    localReposService.list().then(setLocals).catch(() => setLocals([]))
  }, [editing, projectId])

  const githubReady = conn?.connected && conn.status === 'CONNECTED'

  useEffect(() => {
    if (githubReady && !editing) {
      githubService
        .repositories()
        .then((d) => setRepos(d.repositories))
        .catch((err) => setError(errorDetail(err).message))
    }
  }, [githubReady, editing])

  // E4.5: load branches and preselect the default one.
  useEffect(() => {
    if (!githubReady || !repo || source !== 'GITHUB') return
    let cancelled = false
    githubService
      .branches(repo)
      .then((list) => {
        if (cancelled) return
        setBranches(list)
        const def = repos.find((r) => r.full_name === repo)?.default_branch
        setBranch((current) => (current && list.includes(current) ? current : def && list.includes(def) ? def : list[0] ?? ''))
      })
      .catch((err) => setError(errorDetail(err).message))
    return () => {
      cancelled = true
    }
  }, [githubReady, repo, source, repos])

  const defaultBranch = repos.find((r) => r.full_name === repo)?.default_branch
  const availableLocals = locals.filter((l) => !l.linked_project || l.id === existing?.local_repository_id)

  async function onSubmit(e: FormEvent) {
    e.preventDefault()
    setFields({})
    setError(null)
    if (!name.trim()) {
      setFields({ name: 'Project name is required.' })
      return
    }
    setBusy(true)
    try {
      if (editing && existing) {
        await projectsService.update(existing.id, { name, branch: existing.source_type === 'GITHUB' ? branch : null })
        navigate('/projects')
      } else {
        const created = await projectsService.create(
          source === 'GITHUB'
            ? { name, source_type: 'GITHUB', github_repo_full_name: repo, branch }
            : { name, source_type: 'LOCAL', local_repository_id: Number(localId) },
        )
        navigate(`/projects/${created.id}`)
      }
    } catch (err) {
      const detail = errorDetail(err)
      if (detail.fields) setFields(detail.fields)
      else setError(detail.message)
    } finally {
      setBusy(false)
    }
  }

  const canSubmit =
    name.trim() &&
    !busy &&
    (editing || (source === 'GITHUB' ? githubReady && repo && branch : localId))

  return (
    <>
      <div className="top">
        <span>
          <Link to="/projects">Projects</Link> / <b>{editing ? `Edit ${existing?.name ?? ''}` : 'New Project'}</b>
        </span>
      </div>
      <div className="content">
        <form className="card" style={{ maxWidth: 640 }} onSubmit={onSubmit} noValidate>
          <h2 style={{ marginBottom: 16 }}>{editing ? 'Edit Project' : 'Create Project'}</h2>
          {error && <Alert kind="error">{error}</Alert>}
          <Field
            label="Project name"
            value={name}
            maxLength={100}
            onChange={(e) => setName(e.target.value)}
            error={fields.name}
            help="Required, unique among your projects, up to 100 characters."
          />

          <fieldset className="field">
            <legend className="l">Source</legend>
            {editing ? (
              <p className="muted">
                {source === 'GITHUB' ? `GitHub · ${repo}` : `Local · ${existing?.local_repository_name ?? ''}`}
              </p>
            ) : (
              <div className="source-options">
                <label className={`source-opt${source === 'GITHUB' ? ' on' : ''}`}>
                  <input type="radio" name="source" checked={source === 'GITHUB'} onChange={() => setSource('GITHUB')} />
                  <span>
                    <b>GitHub repository</b>
                    <span className="help">A repository from your connected GitHub account</span>
                  </span>
                </label>
                <label className={`source-opt${source === 'LOCAL' ? ' on' : ''}`}>
                  <input type="radio" name="source" checked={source === 'LOCAL'} onChange={() => setSource('LOCAL')} />
                  <span>
                    <b>Local repository</b>
                    <span className="help">A ZIP archive you uploaded</span>
                  </span>
                </label>
              </div>
            )}
          </fieldset>

          {source === 'GITHUB' && !githubReady && conn && (
            <Alert kind="info">
              Connect GitHub first. <Link to="/settings/github">Go to GitHub settings</Link>
            </Alert>
          )}

          {source === 'GITHUB' && githubReady && (
            <>
              {!editing && (
                <div className="field">
                  <label className="l" htmlFor="repo">
                    Repository
                  </label>
                  <select id="repo" className="in" value={repo} onChange={(e) => { setRepo(e.target.value); setBranch('') }}>
                    <option value="">Choose a repository</option>
                    {repos.map((r) => (
                      <option key={r.id} value={r.full_name}>
                        {r.full_name}
                      </option>
                    ))}
                  </select>
                  <div className="help">
                    Don't see a repository?{' '}
                    <Link to="/settings/github">Manage repository access in GitHub settings</Link>
                  </div>
                </div>
              )}
              <div className="field">
                <label className="l" htmlFor="branch">
                  Branch
                </label>
                <select id="branch" className={`in${fields.branch ? ' err' : ''}`} value={branch} onChange={(e) => setBranch(e.target.value)} disabled={!repo}>
                  {branches.length === 0 && <option value={branch}>{branch || 'Choose a repository first'}</option>}
                  {branches.map((b) => (
                    <option key={b} value={b}>
                      {b}
                      {b === defaultBranch ? ' (default)' : ''}
                    </option>
                  ))}
                </select>
                {fields.branch && <div className="err-t">{fields.branch}</div>}
                {editing && <div className="help">The source can't be changed. Scan history from the previous branch is kept.</div>}
              </div>
            </>
          )}

          {source === 'LOCAL' && !editing && (
            <div className="field">
              <label className="l" htmlFor="local">
                Local repository
              </label>
              <select id="local" className={`in${fields.local_repository_id ? ' err' : ''}`} value={localId} onChange={(e) => setLocalId(e.target.value)}>
                <option value="">Choose a local repository</option>
                {availableLocals.map((l) => (
                  <option key={l.id} value={l.id}>
                    {l.name} (v{l.latest_version}, {formatBytes(l.current.archive_size_bytes)})
                  </option>
                ))}
              </select>
              {fields.local_repository_id && <div className="err-t">{fields.local_repository_id}</div>}
              {availableLocals.length === 0 && (
                <div className="help">
                  No unlinked local repositories. <Link to="/settings/local-repositories">Upload one</Link>.
                </div>
              )}
            </div>
          )}

          {!editing && (
            <p className="help" style={{ marginBottom: 16 }}>
              New projects start with default analysis rules, quality thresholds and exclusions. Layer checks start once you
              map layers in Settings.
            </p>
          )}
          <div className="row">
            <Link to="/projects" className="btn">
              Cancel
            </Link>
            <button className="btn p" type="submit" disabled={!canSubmit}>
              {editing ? 'Save' : 'Create Project'}
            </button>
          </div>
        </form>
      </div>
    </>
  )
}
