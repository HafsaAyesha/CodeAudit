/** Error body shape returned by the backend: {"detail": {code, message, fields?}}. */
export type ApiErrorDetail = {
  code: string
  message: string
  fields?: Record<string, string>
  [extra: string]: unknown
}
