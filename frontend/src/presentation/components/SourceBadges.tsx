import type { Project } from '../../business/entities/projects'
import { formatDate } from './format'

/** Source, repository and branch or version, as shown on cards and the project header. */
export function SourceBadges({ project }: { project: Project }) {
  if (project.source_type === 'GITHUB')
    return (
      <>
        <span className="badge nb src">GitHub</span>
        <span className="mono muted">{project.github_repo_full_name}</span>
        <span className="badge nb br">{project.branch}</span>
      </>
    )
  return (
    <>
      <span className="badge nb src">Local</span>
      <span className="muted">
        {project.local_repository_name} · v{project.local_version}
        {project.local_uploaded_at ? ` · uploaded ${formatDate(project.local_uploaded_at)}` : ''}
      </span>
    </>
  )
}
