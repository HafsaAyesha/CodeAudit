import { useState } from 'react'
import { projectsService } from '../../../../business/services/projects'
import { Alert } from '../../../components/Alert'
import { useProject } from '../../../../business/hooks/project'
import type { TabProps } from '../ProjectSettingsPage'
import { useTabSave } from '../../../../business/hooks/useTabSave'

/** MK5.4: excluded paths and Pull Request comments (FR5.19 to FR5.22). */
export default function ExclusionsTab({ settings, catalogue, setDirty, onSaved }: TabProps) {
  const { project } = useProject()
  const { value, setValue, error, busy, save } = useTabSave(
    { exclusions: settings.exclusions, pr_comments_enabled: settings.pr_comments_enabled },
    setDirty,
    onSaved,
  )
  const [entry, setEntry] = useState('')
  const [entryError, setEntryError] = useState<string | null>(null)
  const isGitHub = project.source_type === 'GITHUB'

  function add() {
    const v = entry.trim()
    if (!v) {
      setEntryError('Enter a path or glob pattern.')
      return
    }
    if (value.exclusions.includes(v)) {
      setEntryError(`${v} is already excluded.`) // E5.9
      return
    }
    setEntryError(null)
    setValue({ ...value, exclusions: [...value.exclusions, v] })
    setEntry('')
  }

  return (
    <div className="stack">
      {error && <Alert kind="error">{error}</Alert>}
      <div className="card">
        <h3>Excluded paths</h3>
        <div className="row" style={{ marginBottom: 4 }}>
          <input
            className={`in${entryError ? ' err' : ''}`}
            placeholder="Path or glob pattern"
            aria-label="Path or glob pattern"
            value={entry}
            maxLength={300}
            onChange={(e) => setEntry(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter') {
                e.preventDefault()
                add()
              }
            }}
          />
          <button type="button" className="btn" onClick={add}>
            Add
          </button>
        </div>
        {entryError && <div className="err-t">{entryError}</div>}
        <ul className="excl-list">
          {value.exclusions.map((x) => (
            <li key={x} className="row">
              <span className="mono">{x}</span>
              {catalogue.default_exclusions.includes(x) && <span className="badge nb st-off">Default</span>}
              <span style={{ flex: 1 }} />
              <button
                type="button"
                className="btn sm"
                aria-label={`Remove ${x}`}
                onClick={() => setValue({ ...value, exclusions: value.exclusions.filter((e) => e !== x) })}
              >
                Remove
              </button>
            </li>
          ))}
        </ul>
        <p className="help">Excluded files are not parsed or analysed. Default exclusions can be removed.</p>
      </div>
      <div className="card">
        <h3>Pull Request comments</h3>
        <label className="row choice">
          <input
            type="checkbox"
            role="switch"
            checked={isGitHub && value.pr_comments_enabled}
            disabled={!isGitHub}
            onChange={(e) => setValue({ ...value, pr_comments_enabled: e.target.checked })}
          />
          Publish findings as Pull Request comments
        </label>
        <p className="help">
          {isGitHub
            ? 'Posted after a diff-aware scan of a Pull Request. Only Open findings on changed lines are posted.'
            : 'Available for GitHub projects only.'}
        </p>
      </div>
      <div>
        <button type="button" className="btn p" disabled={busy} onClick={() => save((v) => projectsService.saveExclusions(project.id, v))}>
          Save
        </button>
      </div>
    </div>
  )
}
