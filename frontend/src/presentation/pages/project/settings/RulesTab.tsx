import { useMemo, useState } from 'react'
import type { Severity } from '../../../../business/entities/auth'
import type { Analyser, RuleSetting } from '../../../../business/entities/projects'
import { projectsService } from '../../../../business/services/projects'
import { Alert } from '../../../components/Alert'
import { useProject } from '../../../../business/hooks/project'
import type { TabProps } from '../ProjectSettingsPage'
import { useTabSave } from '../../../../business/hooks/useTabSave'

const SEVERITIES: Severity[] = ['CRITICAL', 'HIGH', 'MEDIUM', 'LOW']
const SHORT: Record<Analyser, string> = { STATIC: 'STATIC', ML: 'ML', ARCHITECTURE: 'ARCH', SE_STANDARDS: 'SE' }

type State = { enabled_analysers: Analyser[]; rule_settings: Record<string, RuleSetting> }

/** MK5.2: analysers and rules, enablement and severity overrides (FR5.7 to FR5.12). */
export default function RulesTab({ settings, catalogue, setDirty, onSaved }: TabProps) {
  const { project } = useProject()
  const { value, setValue, error, setError, busy, save } = useTabSave<State>(
    { enabled_analysers: settings.enabled_analysers, rule_settings: settings.rule_settings },
    setDirty,
    onSaved,
  )
  const [query, setQuery] = useState('')
  const [confirmReset, setConfirmReset] = useState(false)

  const q = query.trim().toLowerCase()
  const groups = useMemo(
    () =>
      catalogue.analysers.map((a) => ({
        ...a,
        shown: a.rules.filter((r) => !q || r.id.toLowerCase().includes(q) || r.name.toLowerCase().includes(q)),
      })),
    [catalogue, q],
  )

  const ruleEnabled = (id: string) => value.rule_settings[id]?.enabled !== false
  const override = (id: string) => value.rule_settings[id]?.severity_override ?? null

  function setRule(id: string, patch: RuleSetting) {
    const next = { ...value.rule_settings[id], ...patch }
    const rs = { ...value.rule_settings }
    if (next.enabled !== false && !next.severity_override) delete rs[id]
    else rs[id] = next
    setValue({ ...value, rule_settings: rs })
  }

  function toggleAnalyser(a: Analyser) {
    const on = value.enabled_analysers.includes(a)
    if (on && value.enabled_analysers.length === 1) {
      setError('At least one analyser must be enabled.') // E5.6
      return
    }
    setError(null)
    setValue({
      ...value,
      enabled_analysers: on ? value.enabled_analysers.filter((x) => x !== a) : [...value.enabled_analysers, a],
    })
  }

  return (
    <div className="stack wide">
      {error && <Alert kind="error">{error}</Alert>}
      <div className="row">
        <input className="in" style={{ maxWidth: 360 }} placeholder="Search rules by ID or name" aria-label="Search rules" value={query} onChange={(e) => setQuery(e.target.value)} />
        <span style={{ flex: 1 }} />
        {confirmReset ? (
          <span className="confirm">
            <span className="small">Restore every analyser and rule to its default?</span>
            <button
              type="button"
              className="btn sm d"
              onClick={() => {
                setValue({ enabled_analysers: ['STATIC', 'ML', 'ARCHITECTURE', 'SE_STANDARDS'], rule_settings: {} })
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
      </div>

      {groups.map((g) => {
        const analyserOn = value.enabled_analysers.includes(g.id)
        const enabledCount = g.rules.filter((r) => ruleEnabled(r.id)).length
        if (q && g.shown.length === 0) return null
        return (
          // Only the Static Analysis Engine (M8) card is shown while the UI is scoped to M1, M5, M6 and M8.
          <div key={g.id} className="card" hidden={g.id !== 'STATIC'}>
            <div className="row" style={{ marginBottom: 12 }}>
              <span className={`badge a-${g.id.toLowerCase()}`}>{SHORT[g.id]}</span>
              <h3 style={{ margin: 0 }}>{g.name}</h3>
              <span className="muted small">
                {g.id === 'ML'
                  ? `${g.rules.length} defect classes · Confidence threshold ${catalogue.ml_confidence_threshold}, fixed by model calibration`
                  : `${g.rules.length} rules · ${enabledCount === g.rules.length ? 'all' : enabledCount} enabled`}
              </span>
              <span style={{ flex: 1 }} />
              <label className="row choice small">
                <input type="checkbox" role="switch" checked={analyserOn} onChange={() => toggleAnalyser(g.id)} aria-label={`${g.name} enabled`} />
                Analyser enabled
              </label>
            </div>
            <div className={`tw${analyserOn ? '' : ' dimmed'}`}>
              <table>
                <thead>
                  <tr>
                    <th>Rule ID</th>
                    <th>Name</th>
                    <th>Description</th>
                    <th>Default severity</th>
                    <th>Enabled</th>
                    <th>Severity override</th>
                  </tr>
                </thead>
                <tbody>
                  {g.shown.map((r) => (
                    <tr key={r.id}>
                      <td className="mono">{r.id}</td>
                      <td className="b">{r.name}</td>
                      <td className="muted small">{r.description}</td>
                      <td>
                        <span className={`badge sev-${r.severity.toLowerCase()}`}>{r.severity}</span>
                      </td>
                      <td>
                        <input type="checkbox" aria-label={`${r.id} enabled`} checked={ruleEnabled(r.id)} disabled={!analyserOn} onChange={(e) => setRule(r.id, { enabled: e.target.checked })} />
                      </td>
                      <td>
                        <select
                          className="in sm"
                          aria-label={`${r.id} severity override`}
                          value={override(r.id) ?? ''}
                          disabled={!analyserOn}
                          onChange={(e) => setRule(r.id, { severity_override: (e.target.value || null) as Severity | null })}
                        >
                          <option value="">Default</option>
                          {SEVERITIES.map((s) => (
                            <option key={s} value={s}>
                              {s}
                            </option>
                          ))}
                        </select>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        )
      })}
      <p className="help">Disabled rules produce no findings. At least one analyser must stay enabled. Changes apply from the next scan.</p>
      <div>
        <button type="button" className="btn p" disabled={busy} onClick={() => save((v) => projectsService.saveRules(project.id, v))}>
          Save
        </button>
      </div>
    </div>
  )
}
