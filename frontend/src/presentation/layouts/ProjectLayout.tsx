import { useCallback, useEffect, useState } from 'react'
import { Link, Outlet, useLocation, useNavigate, useParams } from 'react-router'
import { errorDetail } from '../../business/services/errors'
import type { Project } from '../../business/entities/projects'
import { projectsService } from '../../business/services/projects'
import { Alert } from '../components/Alert'
import { SourceBadges } from '../components/SourceBadges'
import StartScanDialog from '../components/StartScanDialog'
import { ProjectContext } from '../../business/hooks/project'
import { Loading } from '../components/Loading'

const PAGE_NAMES: Record<string, string> = {
  '': 'Dashboard',
  findings: 'Findings',
  fixes: 'AI Fixes',
  scans: 'Scans',
  settings: 'Settings',
}

/** Header shared by a project's Dashboard, Findings, Scans and Settings (FR4.1, FR6.1). */
export default function ProjectLayout() {
  const { projectId } = useParams()
  const location = useLocation()
  const [loaded, setProject] = useState<Project | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [starting, setStarting] = useState(false)
  const navigate = useNavigate()

  const refresh = useCallback(() => {
    projectsService
      .get(Number(projectId))
      .then(setProject)
      .catch((err) => setError(errorDetail(err).message))
  }, [projectId])

  useEffect(refresh, [refresh])

  // Ignore a project left over from a previous route until the new one loads.
  const project = loaded?.id === Number(projectId) ? loaded : null
  const sub = location.pathname.split('/')[3] ?? ''
  const page = PAGE_NAMES[sub] ?? ''

  if (error)
    return (
      <div className="content">
        <Alert kind="error">{error}</Alert>
        <Link to="/projects">Back to projects</Link>
      </div>
    )
  if (!project) return <div className="content"><Loading /></div>

  return (
    <ProjectContext.Provider value={{ project, setProject, refresh, openStartScan: () => setStarting(true) }}>
      <div className="top">
        <span>
          <Link to="/projects">Projects</Link> / {project.name} / <b>{page}</b>
        </span>
      </div>
      <div className="ph">
        <h2>{project.name}</h2>
        <SourceBadges project={project} />
        <span style={{ flex: 1 }} />
        <button
          className="btn p"
          type="button"
          disabled={project.has_active_work}
          title={project.has_active_work ? 'A scan is already running for this project.' : undefined}
          onClick={() => setStarting(true)}
        >
          Start Scan
        </button>
      </div>
      <Outlet />
      {starting && (
        <StartScanDialog
          project={project}
          onClose={() => setStarting(false)}
          onStarted={() => {
            // E6.10: close the dialog and open the Current Scan tab.
            setStarting(false)
            setProject({ ...project, has_active_work: true })
            navigate(`/projects/${project.id}/scans`)
          }}
        />
      )}
    </ProjectContext.Provider>
  )
}
