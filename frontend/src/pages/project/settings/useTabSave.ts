import { useEffect, useState } from 'react'
import { errorDetail } from '../../../api/client'
import type { ProjectSettings } from '../../../api/projects'

/** Shared save logic for a settings tab: reports dirtiness and surfaces API errors. */
export function useTabSave<T>(
  initial: T,
  setDirty: (d: boolean) => void,
  onSaved: (s: ProjectSettings, message: string) => void,
) {
  const [value, setValue] = useState<T>(initial)
  const [saved, setSaved] = useState<T>(initial)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const dirty = JSON.stringify(value) !== JSON.stringify(saved)

  useEffect(() => setDirty(dirty), [dirty, setDirty])

  async function save(fn: (v: T) => Promise<{ message: string; settings: ProjectSettings }>) {
    setBusy(true)
    setError(null)
    try {
      const res = await fn(value)
      setSaved(value)
      onSaved(res.settings, res.message)
    } catch (err) {
      const d = errorDetail(err)
      setError(d.fields ? Object.values(d.fields)[0] ?? d.message : d.message)
    } finally {
      setBusy(false)
    }
  }

  return { value, setValue, dirty, error, setError, busy, save }
}
