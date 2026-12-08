import { useState } from 'react'
import { errorDetail } from '../services/errors'

/** Small helper for forms that submit to the API and show field-level errors. */
export function useSubmit() {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [fields, setFields] = useState<Record<string, string>>({})

  async function run<T>(fn: () => Promise<T>): Promise<T | undefined> {
    setBusy(true)
    setError(null)
    setFields({})
    try {
      return await fn()
    } catch (err) {
      const detail = errorDetail(err)
      setFields(detail.fields ?? {})
      if (!detail.fields || detail.code !== 'validation_error') setError(detail.message)
      return undefined
    } finally {
      setBusy(false)
    }
  }

  return { busy, error, fields, run, setError, setFields }
}
