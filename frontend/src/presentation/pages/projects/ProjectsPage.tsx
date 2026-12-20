import { useEffect, useState } from 'react'
import { Link, useNavigate } from 'react-router'
import type { Severity } from '../../../business/entities/auth'
import { errorDetail } from '../../../business/services/errors'
import type { Project } from '../../../business/entities/projects'
import { projectsService } from '../../../business/services/projects'
import { Alert } from '../../components/Alert'
import { ConfirmButton } from '../../components/ConfirmButton'
import { SourceBadges } from '../../components/SourceBadges'
import { formatDate } from '../../components/format'
import { Loading } from '../../components/Loading'

const SEVERITIES: Severity[] = ['CRITICAL', 'HIGH', 'MEDIUM', 'LOW']

function ProjectCard({ project, onDeleted }: { project: Project; onDeleted: (id: number) => void }) {
  const navigate = useNavigate()
  const [error, setError] = useState<string | null>(null)
  const total = SEVERITIES.reduce((n, s) => n + (project.open_findings[s] ?? 0), 0)

  async function remove() {
    try {
      await projectsService.remove(project.id)
      onDeleted(project.id)
    } catch (err) {
      setError(errorDetail(err).message)
    }
  }

  return (
    <div className="card project-card">
      <div className="row">
        <Link to={`/projects/${project.id}`} className="h3link">
          {project.name}
        </Link>
        <span style={{ flex: 1 }} />
        <button className="btn sm" type="button" onClick={() => navigate(`/projects/${project.id}`)}>
          Open
        </button>
        <button className="btn sm" type="button" onClick={() => navigate(`/projects/${project.id}/edit`)}>
          Edit
        </button>
        <button className="btn sm" type="button" onClick={() => navigate(`/projects/${project.id}/settings`)}>
          Settings
        </button>
        {project.has_active_work ? (
          <button className="btn sm" type="button" disabled title="Wait for the running scan to finish.">
            Delete
          </button>
        ) : (
          <ConfirmButton
            label="Delete"
            question="Delete this project, its settings, scan history and findings?"
            onConfirm={remove}
          />
        )}
      </div>
      <div className="row wrap" style={{ marginTop: 8, gap: 8 }}>
        <SourceBadges project={project} />
      </div>
      {error && (
        <div style={{ marginTop: 8 }}>
          <Alert kind="error">{error}</Alert>
        </div>
      )}
      <div className="muted small" style={{ marginTop: 12 }}>
        {project.last_scan
          ? `Last scan: Scan #${project.last_scan.scan_number} · ${project.last_scan.status} · ${formatDate(
              project.last_scan.finished_at ?? project.last_scan.queued_at,
            )}`
          : 'No scans yet. Open the project to start its first scan.'}
      </div>
      {project.last_scan && (
        <div className="row" style={{ marginTop: 8, gap: 16 }}>
          <b>{total} Open findings</b>
          {SEVERITIES.map((s) => (
            <span key={s} className={`small sev-text-${s.toLowerCase()}`}>
              {s.charAt(0) + s.slice(1).toLowerCase()} {project.open_findings[s] ?? 0}
            </span>
          ))}
        </div>
      )}
    </div>
  )
}

/** MK4.1 (FR4.2 to FR4.6). */
export default function ProjectsPage() {
  const [projects, setProjects] = useState<Project[] | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    projectsService
      .list()
      .then(setProjects)
      .catch((err) => setError(errorDetail(err).message))
  }, [])

  return (
    <>
      <div className="top">
        <b>Projects</b>
      </div>
      <div className="content">
        <div className="row" style={{ marginBottom: 20 }}>
          <h1>Projects</h1>
          <span style={{ flex: 1 }} />
          <Link to="/projects/new" className="btn p">
            + New Project
          </Link>
        </div>
        {error && <Alert kind="error">{error}</Alert>}
        {projects === null ? (
          <Loading />
        ) : projects.length === 0 ? (
          <div className="card center empty">
            <h3>You have no projects yet</h3>
            <p className="muted" style={{ marginBottom: 16 }}>
              Create a project from a GitHub repository or an uploaded ZIP.
            </p>
            <Link to="/projects/new" className="btn p">
              Create Project
            </Link>
          </div>
        ) : (
          <div className="stack wide">
            {projects.map((p) => (
              <ProjectCard key={p.id} project={p} onDeleted={(id) => setProjects((l) => (l ?? []).filter((x) => x.id !== id))} />
            ))}
          </div>
        )}
      </div>
    </>
  )
}
