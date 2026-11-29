import { useCallback, useEffect, useMemo, useState } from 'react'
import { Link, useSearchParams } from 'react-router'
import { errorDetail } from '../../api/client'
import { githubApi, type GitHubConnection, type GitHubRepo } from '../../api/repositories'
import { Alert } from '../../components/Alert'
import { ConfirmButton } from '../../components/ConfirmButton'
import { formatDate, initials, timeAgo } from '../../lib/format'

function Permissions({ conn }: { conn: GitHubConnection }) {
  return (
    <ul className="perm-list">
      {conn.permissions.map((p) => (
        <li key={p.name}>
          <b>{p.name}</b> – {p.access}
          {p.reason ? ` (${p.reason})` : ''}
        </li>
      ))}
    </ul>
  )
}

/** MK3.2: GitHub App connection and accessible repositories (FR3.7 to FR3.14). */
export default function GitHubTab() {
  const [params, setParams] = useSearchParams()
  const [conn, setConn] = useState<GitHubConnection | null>(null)
  const [repos, setRepos] = useState<GitHubRepo[] | null>(null)
  const [refreshedAt, setRefreshedAt] = useState<string | null>(null)
  const [query, setQuery] = useState('')
  const [error, setError] = useState<string | null>(params.get('error'))
  const [notice, setNotice] = useState<string | null>(params.get('connected') ? 'GitHub connected.' : null)
  const [loadingRepos, setLoadingRepos] = useState(false)
  const [redirecting, setRedirecting] = useState(false)

  useEffect(() => {
    if (params.has('error') || params.has('connected')) setParams({}, { replace: true })
  }, [params, setParams])

  const loadRepos = useCallback(async () => {
    setLoadingRepos(true)
    try {
      const data = await githubApi.repositories()
      setRepos(data.repositories)
      setRefreshedAt(data.last_refreshed_at)
      // FR3.9: the count on the connection card follows the refreshed list.
      setConn((c) => (c ? { ...c, repository_count: data.repositories.length } : c))
      setError(null)
    } catch (err) {
      // E3.15: keep the last list and show the error.
      const detail = errorDetail(err)
      setError(detail.message)
      if (detail.code === 'github_invalid') setConn((c) => (c ? { ...c, status: 'INVALID' } : c))
    } finally {
      setLoadingRepos(false)
    }
  }, [])

  useEffect(() => {
    githubApi
      .connection()
      .then((c) => {
        setConn(c)
        if (c.connected && c.status === 'CONNECTED') loadRepos()
      })
      .catch((err) => setError(errorDetail(err).message))
  }, [loadRepos])

  async function authorize() {
    setRedirecting(true)
    try {
      window.location.assign(await githubApi.connect())
    } catch (err) {
      setError(errorDetail(err).message)
      setRedirecting(false)
    }
  }

  async function revoke() {
    try {
      await githubApi.revoke()
      setConn(await githubApi.connection())
      setRepos(null)
      setError(null)
      setNotice('GitHub authorization removed.')
    } catch (err) {
      setError(errorDetail(err).message)
    }
  }

  const filtered = useMemo(
    () => (repos ?? []).filter((r) => r.full_name.toLowerCase().includes(query.trim().toLowerCase())),
    [repos, query],
  )

  if (!conn) return <p className="muted">Loading…</p>

  const connected = conn.connected && conn.status === 'CONNECTED'

  return (
    <div className="stack wide">
      {error && <Alert kind="error">{error}</Alert>}
      {notice && !error && <Alert kind="success">{notice}</Alert>}
      <div className="card">
        <div className="row" style={{ marginBottom: 12 }}>
          <h3 style={{ margin: 0 }}>GitHub connection</h3>
          {connected && <span className="badge st-ok">Connected</span>}
          {conn.status === 'INVALID' && <span className="badge sev-critical">Authorization required</span>}
          {!conn.connected && <span className="badge st-off">Not connected</span>}
        </div>
        {!conn.configured && (
          <Alert kind="info">GitHub integration isn't configured on this server yet.</Alert>
        )}
        {connected ? (
          <>
            <div className="row" style={{ marginBottom: 12 }}>
              <div className="av">{initials(conn.account_login ?? '')}</div>
              <div>
                <div className="b">{conn.account_login}</div>
                <div className="help" style={{ margin: 0 }}>
                  {conn.repository_count ?? 0} repositories accessible
                  {conn.connected_at ? ` · Authorized on ${formatDate(conn.connected_at)}` : ''}
                </div>
              </div>
            </div>
            <div className="l">Permissions granted</div>
            <Permissions conn={conn} />
            <div className="row">
              <a className="btn sm" href={conn.manage_url ?? '#'} target="_blank" rel="noreferrer">
                Manage repository access on GitHub
              </a>
              <ConfirmButton
                label="Revoke Authorization"
                question="Projects keep their history but can't be scanned until you authorize again."
                confirmLabel="Revoke"
                onConfirm={revoke}
              />
            </div>
          </>
        ) : (
          <>
            <p className="muted" style={{ marginBottom: 12 }}>
              {conn.status === 'INVALID'
                ? 'GitHub authorization required. The CodeAudit App was removed or its access was revoked.'
                : 'Connect GitHub to scan your repositories and open fix Pull Requests.'}
            </p>
            <div className="l">CodeAudit requests these repository permissions</div>
            <Permissions conn={conn} />
            <button className="btn p" type="button" onClick={authorize} disabled={!conn.configured || redirecting}>
              Authorize GitHub App
            </button>
          </>
        )}
      </div>

      {connected && (
        <div className="card">
          <h3>GitHub repositories</h3>
          <div className="row" style={{ marginBottom: 12 }}>
            <input
              className="in"
              style={{ maxWidth: 320 }}
              placeholder="Search repositories"
              aria-label="Search repositories"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
            />
            <button className="btn sm" type="button" onClick={loadRepos} disabled={loadingRepos}>
              {loadingRepos ? 'Refreshing…' : 'Refresh'}
            </button>
            {refreshedAt && <span className="help" style={{ margin: 0 }}>Last refreshed {timeAgo(refreshedAt)}</span>}
          </div>
          {repos && filtered.length === 0 ? (
            <p className="muted">No repositories found</p>
          ) : (
            <div className="tw">
              <table>
                <thead>
                  <tr>
                    <th>Repository</th>
                    <th>Visibility</th>
                    <th>Default branch</th>
                    <th>Last updated</th>
                    <th />
                  </tr>
                </thead>
                <tbody>
                  {filtered.map((r) => (
                    <tr key={r.id}>
                      <td className="mono" title={r.full_name}>
                        {r.name}
                      </td>
                      <td>
                        <span className="badge nb s-open">{r.private ? 'Private' : 'Public'}</span>
                      </td>
                      <td>
                        <span className="badge nb br">{r.default_branch}</span>
                      </td>
                      <td className="muted">{r.updated_at ? timeAgo(r.updated_at) : '—'}</td>
                      <td style={{ textAlign: 'right' }}>
                        {r.project ? (
                          <span className="muted small" title={r.project}>
                            In project
                          </span>
                        ) : (
                          <Link className="btn sm" to={`/projects/new?source=github&repo=${encodeURIComponent(r.full_name)}`}>
                            Create Project
                          </Link>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}
    </div>
  )
}
