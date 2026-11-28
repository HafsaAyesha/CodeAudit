import { useId, type InputHTMLAttributes } from 'react'

type Props = InputHTMLAttributes<HTMLInputElement> & {
  label: string
  error?: string
  help?: string
}

/** Labelled input with inline error text (E1.2). */
export function Field({ label, error, help, ...input }: Props) {
  const id = useId()
  return (
    <div className="field">
      <label className="l" htmlFor={id}>
        {label}
      </label>
      <input
        id={id}
        className={`in${error ? ' err' : ''}`}
        aria-invalid={error ? true : undefined}
        aria-describedby={error || help ? `${id}-msg` : undefined}
        {...input}
      />
      {error ? (
        <div id={`${id}-msg`} className="err-t" role="alert">
          {error}
        </div>
      ) : help ? (
        <div id={`${id}-msg`} className="help">
          {help}
        </div>
      ) : null}
    </div>
  )
}
