import { useEffect, useRef, useState, type ReactNode } from 'react'

/** A button that asks "Are you sure?" inline before running a destructive action. */
export function ConfirmButton({
  label,
  confirmLabel,
  question,
  onConfirm,
  className = 'btn sm d',
  triggerClassName,
  disabled,
}: {
  label: ReactNode
  confirmLabel?: string
  question: ReactNode
  onConfirm: () => void | Promise<void>
  className?: string
  /** Style of the first button only, when it differs from the confirming one. */
  triggerClassName?: string
  disabled?: boolean
}) {
  const [asking, setAsking] = useState(false)
  const [busy, setBusy] = useState(false)
  const trigger = useRef<HTMLButtonElement>(null)
  const cancel = useRef<HTMLButtonElement>(null)
  const returnFocus = useRef(false)

  // Keyboard users land on Cancel when the question appears, and back on the
  // first button when it goes away, instead of losing focus to the page.
  useEffect(() => {
    if (asking) cancel.current?.focus()
    else if (returnFocus.current) trigger.current?.focus()
    returnFocus.current = asking
  }, [asking])

  if (!asking)
    return (
      <button ref={trigger} type="button" className={triggerClassName ?? className} onClick={() => setAsking(true)} disabled={disabled}>
        {label}
      </button>
    )
  return (
    <span className="confirm" onKeyDown={(e) => e.key === 'Escape' && !busy && setAsking(false)}>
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
      <button ref={cancel} type="button" className="btn sm" onClick={() => setAsking(false)} disabled={busy}>
        Cancel
      </button>
    </span>
  )
}
