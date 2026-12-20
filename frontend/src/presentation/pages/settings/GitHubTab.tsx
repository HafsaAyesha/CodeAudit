import { useCallback, useEffect, useMemo, useState } from 'react'
import { Link, useSearchParams } from 'react-router'
import { errorDetail } from '../../../business/services/errors'
import type { GitHubConnection, GitHubRepo } from '../../../business/entities/repositories'
import { announceGitHubConnected, githubService, onGitHubConnectedElsewhere } from '../../../business/services/repositories'
import { Alert } from '../../components/Alert'
import { ConfirmButton } from '../../components/ConfirmButton'
import { formatDate, initials, timeAgo } from '../../components/format'
import { Loading } from '../../components/Loading'

/** Requested permissions as a list; granted ones with a check, as in MK3.2. */
function Permissions({ conn, granted = false }: { conn: GitHubConnection; granted?: boolean }) {
  return (
    <ul className={`perm-list${granted ? ' granted' : ''}`}>
      {conn.permissions.map((p) => (
        <li key={p.name}>
          {granted && (
            <svg className="ok-ico" viewBox="0 0 24 24" aria-hidden="true">
              <circle cx="12" cy="12" r="9" />
              <path d="M8 12l3 3 5-6" />
            </svg>
          )}
          <span>
            <b>{p.name}</b>{' '}
            <span className={granted ? 'muted' : ''}>
              – {p.access}
              {p.reason ? ` (${p.reason})` : ''}
            </span>
          </span>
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
  const [notice, setNotice] = useState<string | null>(
    params.get('connected')
      ? 'GitHub connected.'
      : params.get('updated')
        ? 'Repository access updated on GitHub.'
        : null,
  )
  const [loadingRepos, setLoadingRepos] = useState(false)
  const [redirecting, setRedirecting] = useState(false)
  const [waiting, setWaiting] = useState(false)

  useEffect(() => {
    // GitHub finished in this tab: tell the CodeAudit tab that opened it to reload.
    if (params.has('connected')) announceGitHubConnected()
    if (params.has('error') || params.has('connected') || params.has('updated')) {
      setParams({}, { replace: true })
    }
  }, [params, setParams])

  const loadRepos = useCallback(async () => {
    setLoadingRepos(true)
    try {
      const data = await githubService.repositories()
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

  const loadConnection = useCallback(
    () =>
      githubService
        .connection()
        .then((c) => {
          setConn(c)
          if (c.connected && c.status === 'CONNECTED') loadRepos()
          return c
        })
        .catch((err) => {
          setError(errorDetail(err).message)
          return null
        }),
    [loadRepos],
  )

  useEffect(() => {
    loadConnection()
  }, [loadConnection])

  // While authorization runs in the other tab: reload when it reports success, or when the
  // user comes back to this tab.
  useEffect(() => {
    if (!waiting) return
    const check = () => {
      if (document.visibilityState === 'hidden') return
      loadConnection().then((c) => {
        if (c?.connected && c.status === 'CONNECTED') {
          setWaiting(false)
          setError(null)
          setNotice('GitHub connected.')
        }
      })
    }
    const stopListening = onGitHubConnectedElsewhere(check)
    window.addEventListener('focus', check)
    document.addEventListener('visibilitychange', check)
    return () => {
      stopListening()
      window.removeEventListener('focus', check)
      document.removeEventListener('visibilitychange', check)
    }
  }, [waiting, loadConnection])

  // FR3.10: after changing repository access on GitHub in another tab, show the new list
  // as soon as the user comes back.
  const [managing, setManaging] = useState(false)
  useEffect(() => {
    if (!managing) return
    const reload = () => {
      if (document.visibilityState === 'hidden') return
      setManaging(false)
      loadRepos()
    }
    window.addEventListener('focus', reload)
    document.addEventListener('visibilitychange', reload)
    return () => {
      window.removeEventListener('focus', reload)
      document.removeEventListener('visibilitychange', reload)
    }
  }, [managing, loadRepos])

  async function authorize() {
    if (redirecting) return
    setRedirecting(true)
    setError(null)
    // Opened during the click so popup blockers allow it; the address comes after.
    const tab = window.open('', '_blank')
    try {
      const url = await githubService.connect()
      if (tab && !tab.closed) {
        tab.opener = null
        tab.location.href = url
        setWaiting(true)
        setNotice('Finish authorizing in the new GitHub tab. This page updates when you come back.')
        setRedirecting(false)
      } else {
        window.location.assign(url) // new tab blocked: continue in this one
      }
    } catch (err) {
      tab?.close()
      setError(errorDetail(err).message)
      setRedirecting(false)
    }
  }

  async function revoke() {
    try {
      await githubService.revoke()
      setConn(await githubService.connection())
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

  if (!conn) return <Loading />

  const connected = conn.connected && conn.status === 'CONNECTED'

  return (
    <div className="stack wide">
      {error && <Alert kind="error">{error}</Alert>}
      {notice && !error && <Alert kind={waiting ? 'info' : 'success'}>{notice}</Alert>}
      <div className="card">
        <div className="row" style={{ marginBottom: 12 }}>
          <h3 style={{ margin: 0 }}>GitHub connection</h3>
          {connected && <span className="badge nb st-ok">Connected</span>}
          {conn.status === 'INVALID' && <span className="badge nb sev-critical">Authorization required</span>}
          {!conn.connected && <span className="badge nb st-off">Not connected</span>}
          {connected && (
            <>
              <span style={{ flex: 1 }} />
              <a className="btn" href={conn.manage_url ?? '#'}
                target="_blank"
                rel="noreferrer"
                onClick={() => setManaging(true)}
              >
                Manage repository access on GitHub
                <svg viewBox="0 0 24 24" aria-hidden="true">
                  <path d="M14 4h6v6M20 4l-9 9M18 14v6H4V6h6" />
                </svg>
              </a>
              <ConfirmButton
                label="Revoke Authorization"
                question="Projects keep their history but can't be scanned until you authorize again."
                confirmLabel="Revoke"
                className="btn d"
                onConfirm={revoke}
              />
            </>
          )}
        </div>
        {!conn.configured && (
          <Alert kind="info">GitHub integration isn't configured on this server yet.</Alert>
        )}
        {connected ? (
          <>
            <div className="row" style={{ marginBottom: 12 }}>
              <div className="av org">{initials(conn.account_login ?? '')}</div>
              <div>
                <div className="b mono">{conn.account_login}</div>
                <div className="help" style={{ margin: 0 }}>
                  {conn.repository_count === null
                    ? 'Repository count unknown. Use Refresh.'
                    : `${conn.repository_count} repositories accessible`}
                  {conn.connected_at ? ` · Authorized on ${formatDate(conn.connected_at)}` : ''}
                </div>
              </div>
            </div>
            <div className="b" style={{ margin: '6px 0 8px' }}>
              Permissions granted
            </div>
            <Permissions conn={conn} granted />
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
              <svg viewBox="0 0 24 24" aria-hidden="true">
                <path d="M9 19c-4 1.5-4-2-6-2.5m12 5v-3.5c0-1 .1-1.4-.5-2 2.8-.3 5.5-1.4 5.5-6a4.6 4.6 0 00-1.3-3.2 4.2 4.2 0 00-.1-3.2s-1-.3-3.4 1.3a11.6 11.6 0 00-6.2 0C6.6 2.3 5.6 2.6 5.6 2.6a4.2 4.2 0 00-.1 3.2A4.6 4.6 0 004.2 9c0 4.6 2.7 5.7 5.5 6-.6.6-.6 1.2-.5 2V21" />
              </svg>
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
                        <span className="badge nb st-off">{r.private ? 'Private' : 'Public'}</span>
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
