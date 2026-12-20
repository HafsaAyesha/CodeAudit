type Props = { label?: string; className?: string }

/** A spinner with a short label, announced to screen readers while content loads. */
export function Loading({ label = 'Loading…', className = '' }: Props) {
  return (
    <div className={`loading ${className}`.trim()} role="status" aria-live="polite">
      <span className="spinner" aria-hidden="true" />
      <span>{label}</span>
    </div>
  )
}
