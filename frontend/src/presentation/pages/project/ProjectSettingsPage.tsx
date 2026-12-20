import { useEffect, useState } from 'react'
import { errorDetail } from '../../../business/services/errors'
import type { Catalogue, ProjectSettings } from '../../../business/entities/projects'
import { projectsService } from '../../../business/services/projects'
import { Alert } from '../../components/Alert'
import { useProject } from '../../../business/hooks/project'
import ArchitectureTab from './settings/ArchitectureTab'
import ExclusionsTab from './settings/ExclusionsTab'
import RulesTab from './settings/RulesTab'
import ThresholdsTab from './settings/ThresholdsTab'
import { Loading } from '../../components/Loading'

const TABS = ['Architecture', 'Analysis Rules', 'Quality Thresholds', 'Exclusions and PR Comments'] as const
type Tab = (typeof TABS)[number]
// Hidden while the UI is scoped to M1, M5, M6 and M8: Architecture configures only M11, Quality Thresholds only M12.
const HIDDEN_TABS: Tab[] = ['Architecture', 'Quality Thresholds']

export type TabProps = {
  settings: ProjectSettings
  catalogue: Catalogue
  onSaved: (settings: ProjectSettings, message: string) => void
  setDirty: (dirty: boolean) => void
}

/** MK5: project settings, one tab per area. Unsaved changes are confirmed on tab switch (E5.12). */
export default function ProjectSettingsPage() {
  const { project } = useProject()
  const [tab, setTab] = useState<Tab>('Analysis Rules')
  const [pending, setPending] = useState<Tab | null>(null)
  const [dirty, setDirty] = useState(false)
  const [settings, setSettings] = useState<ProjectSettings | null>(null)
  const [catalogue, setCatalogue] = useState<Catalogue | null>(null)
  const [message, setMessage] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  // Remounting a tab discards its local edits.
  const [version, setVersion] = useState(0)

  useEffect(() => {
    Promise.all([projectsService.settings(project.id), projectsService.catalogue()])
      .then(([s, c]) => {
        setSettings(s)
        setCatalogue(c)
      })
      .catch((err) => setError(errorDetail(err).message))
  }, [project.id])

  function switchTo(next: Tab) {
    if (next === tab) return
    if (dirty) {
      setPending(next)
      return
    }
    setTab(next)
    setMessage(null)
  }

  function discard() {
    if (!pending) return
    setDirty(false)
    setVersion((v) => v + 1)
    setTab(pending)
    setPending(null)
    setMessage(null)
  }

  return (
    <div className="content">
      <h1>Project settings</h1>
      <div className="tabs" role="tablist">
        {TABS.map((t) => (
          <button key={t} type="button" role="tab" aria-selected={t === tab} hidden={HIDDEN_TABS.includes(t)} className={`tab tabbtn${t === tab ? ' active' : ''}`} onClick={() => switchTo(t)}>
            {t}
          </button>
        ))}
      </div>
      {pending && (
        <div className="alert alert-info row" role="alert">
          <span style={{ flex: 1 }}>You have unsaved changes on this tab. Discard them?</span>
          <button type="button" className="btn sm d" onClick={discard}>
            Discard changes
          </button>
          <button type="button" className="btn sm" onClick={() => setPending(null)}>
            Keep editing
          </button>
        </div>
      )}
      {error && <Alert kind="error">{error}</Alert>}
      {message && <Alert kind="success">{message}</Alert>}
      {settings && catalogue ? (
        (() => {
          const props: TabProps = {
            settings,
            catalogue,
            setDirty,
            onSaved: (s, msg) => {
              setSettings(s)
              setDirty(false)
              setMessage(msg)
            },
          }
          const key = `${tab}-${version}`
          if (tab === 'Architecture') return <ArchitectureTab key={key} {...props} />
          if (tab === 'Analysis Rules') return <RulesTab key={key} {...props} />
          if (tab === 'Quality Thresholds') return <ThresholdsTab key={key} {...props} />
          return <ExclusionsTab key={key} {...props} />
        })()
      ) : (
        !error && <Loading />
      )}
    </div>
  )
}
