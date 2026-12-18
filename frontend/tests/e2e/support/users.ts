import { randomUUID } from 'node:crypto'

/** The password every E2E user gets; it meets the registration rules (letters and numbers). */
export const E2E_PASSWORD = 'E2eSecret123'

/** A fresh user per test, so tests never share accounts or data. */
export function uniqueUser(label = 'user') {
  const id = `${Date.now()}-${randomUUID().slice(0, 8)}`
  return {
    fullName: `E2E ${label}`,
    email: `e2e-${label}-${id}@example.test`,
    password: E2E_PASSWORD,
  }
}
