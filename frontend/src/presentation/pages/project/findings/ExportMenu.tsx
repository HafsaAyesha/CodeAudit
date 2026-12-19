import { useEffect, useRef, useState } from 'react'
import { errorDetail } from '../../../../business/services/errors'
import type { ExportContent, FindingFilters } from '../../../../business/entities/findings'
import { findingsService } from '../../../../business/services/findings'
import { downloadBlob } from '../../../components/download'

type Props = { projectId: number; scanNumber: number; filters: FindingFilters; architectureRan: boolean }

const CONTENTS: { value: ExportContent; label: string }[] = [
  { value: 'findings', label: 'Findings (current filters)' },
  { value: 'quality', label: 'Code-quality report' },
  { value: 'architecture', label: 'Architecture-conformance report' },
  { value: 'summary', label: 'Scan summary' },
]

/** Export popover on MK8.1 (FR8.9 to FR8.11, E8.9, E8.10). */
export default function ExportMenu({ projectId, scanNumber, filters, architectureRan }: Props) {
  const [open, setOpen] = useState(false)
  const [content, setContent] = useState<ExportContent>('findings')
  const [format, setFormat] = useState<'csv' | 'json'>('csv')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const ref = useRef<HTMLDivElement>(null)

  useEffect(() => {
    if (!open) return
    const onDown = (e: MouseEvent) => ref.current && !ref.current.contains(e.target as Node) && setOpen(false)
    document.addEventListener('mousedown', onDown)
    return () => document.removeEventListener('mousedown', onDown)
  }, [open])

  async function download() {
    setBusy(true)
    setError(null)
    try {
      const { blob, name } = await findingsService.export(projectId, content, format, scanNumber, filters)
      downloadBlob(blob, name)
      setOpen(false)
    } catch (err) {
      setError(errorDetail(err).message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="popover-wrap" ref={ref}>
      <button type="button" className="btn" aria-expanded={open} onClick={() => setOpen(!open)}>
        Export ▾
      </button>
      {open && (
        <div className="card popover" role="dialog" aria-label="Export">
          <div className="small b muted" style={{ marginBottom: 8 }}>
            WHAT TO EXPORT
          </div>
          {CONTENTS.map((c) => {
            const disabled = c.value === 'architecture' && !architectureRan
            return (
              // The architecture-conformance report (M11) is hidden while the UI is scoped to M1, M5, M6 and M8.
              <label key={c.value} className={`row choice${disabled ? ' dimmed' : ''}`} hidden={c.value === 'architecture'}>
                <input
                  type="radio"
                  name="export-content"
                  checked={content === c.value}
                  disabled={disabled}
                  onChange={() => setContent(c.value)}
                />
                <span>
                  {c.label}
                  {disabled && (
                    <span className="help" style={{ display: 'block', margin: 0 }}>
                      The architecture check did not run in this scan.
                    </span>
                  )}
                </span>
              </label>
            )
          })}
          <div className="small b muted" style={{ margin: '12px 0 8px' }}>
            FORMAT
          </div>
          <div className="row" style={{ marginBottom: 14 }}>
            {(['csv', 'json'] as const).map((f) => (
              <label key={f} className="row choice">
                <input type="radio" name="export-format" checked={format === f} onChange={() => setFormat(f)} />
                {f.toUpperCase()}
              </label>
            ))}
          </div>
          {error && (
            <p className="err-t" role="alert" style={{ marginBottom: 8 }}>
              {error}
            </p>
          )}
          <button type="button" className="btn p full" disabled={busy} onClick={download}>
            {busy ? 'Preparing…' : error ? 'Retry' : 'Download'}
          </button>
        </div>
      )}
    </div>
  )
}
