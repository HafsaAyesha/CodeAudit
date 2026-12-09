import { createContext, useContext } from 'react'
import type { Project } from '../entities/projects'

export type ProjectState = {
  project: Project
  setProject: (p: Project) => void
  refresh: () => void
  openStartScan: () => void
}

export const ProjectContext = createContext<ProjectState | null>(null)

export function useProject(): ProjectState {
  const ctx = useContext(ProjectContext)
  if (!ctx) throw new Error('useProject must be used inside ProjectLayout')
  return ctx
}
