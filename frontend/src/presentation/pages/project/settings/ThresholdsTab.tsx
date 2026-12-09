import { useState } from 'react'
import type { DocTarget, Thresholds } from '../../../../business/entities/projects'
import { projectsService } from '../../../../business/services/projects'
import { Alert } from '../../../components/Alert'
import { useProject } from '../../../../business/hooks/project'
import type { TabProps } from '../ProjectSettingsPage'
import { useTabSave } from '../../../../business/hooks/useTabSave'

type NumKey = Exclude<keyof Thresholds, 'docstrings_required'>
type Form = Record<NumKey, string> & { docstrings_required: DocTarget[] }

const NUMBERS: { key: NumKey; label: string; unit: string; group: 'size' | 'dup' }[] = [
  { key: 'max_function_lines', label: 'Max function length', unit: 'lines', group: 'size' },
  { key: 'max_class_lines', label: 'Max class length', unit: 'lines', group: 'size' },
  { key: 'max_module_lines', label: 'Max module length', unit: 'lines', group: 'size' },
  { key: 'max_nesting', label: 'Max nesting depth', unit: 'levels', group: 'size' },
  { key: 'max_complexity', label: 'Max cyclomatic complexity', unit: '', group: 'size' },
  { key: 'min_duplicate_lines', label: 'Minimum duplicate block', unit: 'lines', group: 'dup' },
]

const DOCS: { key: DocTarget; label: string; help: string }[] = [
  { key: 'MODULE', label: 'Modules', help: 'Docstring at the top of each file' },
  { key: 'CLASS', label: 'Classes', help: 'Every class' },
  { key: 'PUBLIC_FUNCTION', label: 'Public functions', help: 'Functions without a leading underscore' },
  { key: 'METHOD', label: 'Methods', help: 'Methods inside classes' },
]

const toForm = (t: Thresholds): Form => ({
  ...(Object.fromEntries(NUMBERS.map(({ key }) => [key, String(t[key])])) as Record<NumKey, string>),
  docstrings_required: t.docstrings_required,
})

const valid = (v: string) => /^\d+$/.test(v.trim()) && Number(v) > 0

/** MK5.3: size, complexity, duplication and docstring thresholds (FR5.13 to FR5.18). */
export default function ThresholdsTab({ settings, catalogue, setDirty, onSaved }: TabProps) {
  const { project } = useProject()
  const { value, setValue, error, busy, save } = useTabSave<Form>(toForm(settings.thresholds), setDirty, onSaved)
  const [confirmReset, setConfirmReset] = useState(false)
  const invalid = NUMBERS.some(({ key }) => !valid(value[key]))
  const defaults = catalogue.default_thresholds

  const field = (n: (typeof NUMBERS)[number]) => (
    <div className="field threshold" key={n.key}>
      <label className="l" htmlFor={n.key}>
        {n.label}
      </label>
      <div className="row" style={{ gap: 8 }}>
        <input
          id={n.key}
          className={`in${valid(value[n.key]) ? '' : ' err'}`}
          style={{ maxWidth: 120 }}
          inputMode="numeric"
          value={value[n.key]}
          onChange={(e) => setValue({ ...value, [n.key]: e.target.value })}
        />
        <span className="muted">{n.unit}</span>
      </div>
      {valid(value[n.key]) ? (
        <div className="help">
          Default: {defaults[n.key].toLocaleString()} {n.unit}
        </div>
      ) : (
        <div className="err-t">Enter a whole number greater than 0.</div>
      )}
    </div>
  )

  function toggleDoc(k: DocTarget) {
    const list = value.docstrings_required
    setValue({ ...value, docstrings_required: list.includes(k) ? list.filter((x) => x !== k) : [...list, k] })
  }

  return (
    <div className="stack">
      {error && <Alert kind="error">{error}</Alert>}
      <div className="card">
        <h3>Size and complexity</h3>
        <p className="muted small" style={{ marginBottom: 12 }}>
          Code that exceeds these limits is reported by SE Standards.
        </p>
        <div className="grid2">{NUMBERS.filter((n) => n.group === 'size').map(field)}</div>
      </div>
      <div className="card">
        <h3>Duplication</h3>
        {NUMBERS.filter((n) => n.group === 'dup').map(field)}
      </div>
      <div className="card">
        <h3>Docstrings required for</h3>
        {DOCS.map((d) => (
          <label key={d.key} className="row choice" style={{ marginBottom: 8 }}>
            <input type="checkbox" checked={value.docstrings_required.includes(d.key)} onChange={() => toggleDoc(d.key)} />
            <span>
              <b>{d.label}</b> <span className="muted small">{d.help}</span>
            </span>
          </label>
        ))}
      </div>
      <div className="row">
        {confirmReset ? (
          <span className="confirm">
            <span className="small">Restore the default thresholds?</span>
            <button
              type="button"
              className="btn sm d"
              onClick={() => {
                setValue(toForm(defaults))
                setConfirmReset(false)
              }}
            >
              Reset
            </button>
            <button type="button" className="btn sm" onClick={() => setConfirmReset(false)}>
              Cancel
            </button>
          </span>
        ) : (
          <button type="button" className="btn" onClick={() => setConfirmReset(true)}>
            Reset to Defaults
          </button>
        )}
        <button
          type="button"
          className="btn p"
          disabled={busy || invalid}
          onClick={() =>
            save((v) =>
              projectsService.saveThresholds(project.id, {
                ...(Object.fromEntries(NUMBERS.map(({ key }) => [key, Number(v[key])])) as Record<NumKey, number>),
                docstrings_required: v.docstrings_required,
              }),
            )
          }
        >
          Save
        </button>
      </div>
    </div>
  )
}
