import { useState, type ReactNode } from 'react'

/** A button that asks "Are you sure?" inline before running a destructive action. */
export function ConfirmButton({
  label,
  confirmLabel,
  question,
  onConfirm,
  className = 'btn sm d',
  disabled,
}: {
  label: string
  confirmLabel?: string
  question: ReactNode
  onConfirm: () => void | Promise<void>
  className?: string
  disabled?: boolean
}) {
  const [asking, setAsking] = useState(false)
  const [busy, setBusy] = useState(false)
  if (!asking)
    return (
      <button type="button" className={className} onClick={() => setAsking(true)} disabled={disabled}>
        {label}
      </button>
    )
  return (
    <span className="confirm">
      <span className="small">{question}</span>
      <button
        type="button"
        className={className}
        disabled={busy}
        onClick={async () => {
          setBusy(true)
          try {
            await onConfirm()
          } finally {
            setBusy(false)
            setAsking(false)
          }
        }}
      >
        {confirmLabel ?? label}
      </button>
      <button type="button" className="btn sm" onClick={() => setAsking(false)} disabled={busy}>
        Cancel
      </button>
    </span>
  )
}
