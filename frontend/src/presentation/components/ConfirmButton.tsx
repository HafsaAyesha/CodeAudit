import { useEffect, useRef, useState, type ReactNode } from 'react'

/** A button that asks "Are you sure?" before running a destructive action: inline, or in a
 * small pop-up dialog with `dialog`. */
export function ConfirmButton({
  label,
  confirmLabel,
  question,
  onConfirm,
  className = 'btn sm d',
  triggerClassName,
  disabled,
  dialog = false,
  detail,
}: {
  label: ReactNode
  confirmLabel?: string
  question: ReactNode
  onConfirm: () => void | Promise<void>
  className?: string
  /** Style of the first button only, when it differs from the confirming one. */
  triggerClassName?: string
  disabled?: boolean
  /** Ask in a pop-up dialog instead of inline. */
  dialog?: boolean
  /** Dialog only: a line under the question. */
  detail?: ReactNode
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

  const run = async () => {
    setBusy(true)
    try {
      await onConfirm()
    } finally {
      setBusy(false)
      setAsking(false)
    }
  }

  const triggerButton = (
    <button ref={trigger} type="button" className={triggerClassName ?? className} onClick={() => setAsking(true)} disabled={disabled}>
      {label}
    </button>
  )
  if (!asking) return triggerButton
  if (dialog)
    return (
      <>
        {triggerButton}
        <div
          className="overlay mid"
          onMouseDown={(e) => e.target === e.currentTarget && !busy && setAsking(false)}
          onKeyDown={(e) => e.key === 'Escape' && !busy && setAsking(false)}
        >
          <div className="card modal sm" role="alertdialog" aria-modal="true" aria-labelledby="confirm-q">
            <div className="modal-b">
              <h3 id="confirm-q" style={{ margin: 0 }}>
                {question}
              </h3>
              {detail && <p className="muted" style={{ margin: '8px 0 0' }}>{detail}</p>}
            </div>
            <div className="row modal-f">
              <button ref={cancel} type="button" className="btn" onClick={() => setAsking(false)} disabled={busy}>
                Cancel
              </button>
              <button type="button" className={className} disabled={busy} onClick={run}>
                {confirmLabel ?? label}
              </button>
            </div>
          </div>
        </div>
      </>
    )
  return (
    <span className="confirm" onKeyDown={(e) => e.key === 'Escape' && !busy && setAsking(false)}>
      <span className="small">{question}</span>
      <button
        type="button"
        className={className}
        disabled={busy}
        onClick={run}
      >
        {confirmLabel ?? label}
      </button>
      <button ref={cancel} type="button" className="btn sm" onClick={() => setAsking(false)} disabled={busy}>
        Cancel
      </button>
    </span>
  )
}
