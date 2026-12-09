import { useEffect, useMemo, useState } from 'react'
import type { Layer } from '../../../../business/entities/projects'
import { projectsService } from '../../../../business/services/projects'
import { Alert } from '../../../components/Alert'
import { useProject } from '../../../../business/hooks/project'
import type { TabProps } from '../ProjectSettingsPage'
import { useTabSave } from '../../../../business/hooks/useTabSave'

type Arch = { layers: Layer[]; allowed: [string, string][] }

/** MK5.1: layers, mapped paths and allowed dependency directions (FR5.1 to FR5.6). */
export default function ArchitectureTab({ settings, setDirty, onSaved }: TabProps) {
  const { project } = useProject()
  const initial: Arch = {
    layers: settings.architecture.layers.map(({ name, description, paths }) => ({ name, description, paths })),
    allowed: settings.architecture.allowed,
  }
  const { value, setValue, error, setError, busy, save } = useTabSave(initial, setDirty, onSaved)
  const [folders, setFolders] = useState<string[] | null>(null)
  const [folderError, setFolderError] = useState<string | null>(null)
  const [newName, setNewName] = useState('')
  const [newDesc, setNewDesc] = useState('')
  const [target, setTarget] = useState<string>('')

  useEffect(() => {
    projectsService
      .folders(project.id)
      .then(setFolders)
      .catch(() => setFolderError('The folder list could not be loaded.'))
  }, [project.id])

  const owner = useMemo(() => {
    const map = new Map<string, string>()
    value.layers.forEach((l) => l.paths.forEach((p) => map.set(p, l.name)))
    return map
  }, [value.layers])

  const names = value.layers.map((l) => l.name)
  const unmapped = value.layers.filter((l) => l.paths.length === 0)

  function addLayer() {
    const name = newName.trim()
    if (!name) return
    if (names.some((n) => n.toLowerCase() === name.toLowerCase())) {
      setError('Layer name already exists.')
      return
    }
    setError(null)
    setValue({ ...value, layers: [...value.layers, { name, description: newDesc.trim() || null, paths: [] }] })
    setNewName('')
    setNewDesc('')
    if (!target) setTarget(name)
  }

  function updateLayer(i: number, patch: Partial<Layer>) {
    const old = value.layers[i]!
    const layers = value.layers.map((l, j) => (j === i ? { ...l, ...patch } : l))
    let allowed = value.allowed
    if (patch.name && patch.name !== old.name)
      allowed = allowed.map(([a, b]) => [a === old.name ? patch.name! : a, b === old.name ? patch.name! : b])
    setValue({ layers, allowed })
  }

  function removeLayer(i: number) {
    const gone = value.layers[i]!.name
    setValue({
      layers: value.layers.filter((_, j) => j !== i),
      allowed: value.allowed.filter(([a, b]) => a !== gone && b !== gone),
    })
  }

  function mapFolder(path: string) {
    const layerIndex = value.layers.findIndex((l) => l.name === target)
    if (layerIndex < 0) return
    const current = owner.get(path)
    if (current && current !== target) {
      setError(`${path} already belongs to ${current}.`) // E5.3
      return
    }
    setError(null)
    const layer = value.layers[layerIndex]!
    if (!layer.paths.includes(path)) updateLayer(layerIndex, { paths: [...layer.paths, path].sort() })
  }

  function unmapPath(i: number, path: string) {
    updateLayer(i, { paths: value.layers[i]!.paths.filter((p) => p !== path) })
  }

  const isAllowed = (a: string, b: string) => value.allowed.some(([x, y]) => x === a && y === b)
  function toggle(a: string, b: string) {
    setValue({
      ...value,
      allowed: isAllowed(a, b) ? value.allowed.filter(([x, y]) => !(x === a && y === b)) : [...value.allowed, [a, b]],
    })
  }

  function onSave() {
    if (unmapped.length) {
      setError('Map at least one path to each layer.') // E5.5
      return
    }
    save((v) => projectsService.saveArchitecture(project.id, v))
  }

  return (
    <div className="stack wide">
      {value.layers.length === 0 && (
        <Alert kind="info">No layers are mapped, so layer checks are off. Dependency cycles between modules are still reported.</Alert>
      )}
      {error && <Alert kind="error">{error}</Alert>}

      <div className="card">
        <h3>Layers</h3>
        {value.layers.length > 0 && (
          <div className="tw" style={{ marginBottom: 12 }}>
            <table>
              <thead>
                <tr>
                  <th>Name</th>
                  <th>Description</th>
                  <th>Mapped paths</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {value.layers.map((l, i) => (
                  <tr key={i}>
                    <td>
                      <input className="in" aria-label={`Layer ${i + 1} name`} value={l.name} maxLength={100} onChange={(e) => updateLayer(i, { name: e.target.value })} />
                    </td>
                    <td>
                      <input className="in" aria-label={`Layer ${i + 1} description`} value={l.description ?? ''} onChange={(e) => updateLayer(i, { description: e.target.value })} />
                    </td>
                    <td>
                      {l.paths.length === 0 ? (
                        <span className="err-t">No paths mapped</span>
                      ) : (
                        <div className="row wrap" style={{ gap: 6 }}>
                          {l.paths.map((p) => (
                            <span key={p} className="chip mono">
                              {p}
                              <button type="button" aria-label={`Remove ${p}`} onClick={() => unmapPath(i, p)}>
                                ×
                              </button>
                            </span>
                          ))}
                        </div>
                      )}
                    </td>
                    <td>
                      <button type="button" className="btn sm d" onClick={() => removeLayer(i)}>
                        Remove
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        <div className="row">
          <input className="in" placeholder="Layer name" aria-label="New layer name" value={newName} maxLength={100} onChange={(e) => setNewName(e.target.value)} style={{ maxWidth: 220 }} />
          <input className="in" placeholder="Description (optional)" aria-label="New layer description" value={newDesc} onChange={(e) => setNewDesc(e.target.value)} />
          <button type="button" className="btn" onClick={addLayer} disabled={!newName.trim()}>
            + Add Layer
          </button>
        </div>
      </div>

      <div className="card">
        <h3>Repository folders</h3>
        {folderError && <Alert kind="error">{folderError}</Alert>}
        {value.layers.length > 0 && (
          <div className="row" style={{ marginBottom: 12 }}>
            <label className="small muted" htmlFor="map-target">
              Map folders to
            </label>
            <select id="map-target" className="in" style={{ maxWidth: 240 }} value={target} onChange={(e) => setTarget(e.target.value)}>
              <option value="">Choose a layer</option>
              {names.map((n) => (
                <option key={n} value={n}>
                  {n}
                </option>
              ))}
            </select>
          </div>
        )}
        {folders === null && !folderError ? (
          <p className="muted">Loading folders…</p>
        ) : (
          <div className="folders">
            {(folders ?? []).map((f) => {
              const depth = f.split('/').length - 1
              const mappedTo = owner.get(f)
              return (
                <div key={f} className="folder row" style={{ paddingLeft: 8 + depth * 18 }}>
                  <span className="mono">{f.split('/').pop()}</span>
                  <span style={{ flex: 1 }} />
                  {mappedTo ? (
                    <span className="badge nb st-ok">{mappedTo}</span>
                  ) : (
                    <span className="small muted">Unmapped</span>
                  )}
                  <button type="button" className="btn sm" disabled={!target || mappedTo === target} onClick={() => mapFolder(f)}>
                    Map{target ? ` to ${target}` : ''}
                  </button>
                </div>
              )
            })}
          </div>
        )}
        <p className="help">A path belongs to one layer only. Unmapped folders are not checked for layer rules.</p>
      </div>

      {value.layers.length > 1 && (
        <div className="card">
          <h3>Dependency rules</h3>
          <p className="muted small" style={{ marginBottom: 12 }}>
            Tick the import directions that are allowed. Rows import from columns.
          </p>
          <div className="tw">
            <table className="matrix">
              <thead>
                <tr>
                  <th>From \ To</th>
                  {names.map((n) => (
                    <th key={n}>{n}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {names.map((from) => (
                  <tr key={from}>
                    <td className="b">{from}</td>
                    {names.map((to) => (
                      <td key={to} className="center">
                        {from === to ? (
                          <span className="muted">—</span>
                        ) : (
                          <input type="checkbox" aria-label={`${from} may import ${to}`} checked={isAllowed(from, to)} onChange={() => toggle(from, to)} />
                        )}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="help">Any other import between layers is reported. Dependency cycles between modules or layers are always reported.</p>
        </div>
      )}

      <div>
        <button type="button" className="btn p" onClick={onSave} disabled={busy}>
          Save
        </button>
      </div>
    </div>
  )
}
