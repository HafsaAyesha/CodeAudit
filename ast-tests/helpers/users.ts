import { randomUUID } from 'node:crypto'

export type User = { fullName: string; email: string; password: string }

/** Meets CodeAudit's password rule: 8+ characters with letters and numbers. */
export const PASSWORD = 'AstSecret123'

/** A new, unique user, so tests never share an account by accident. */
export function newUser(label = 'user'): User {
  const id = `${Date.now()}-${randomUUID().slice(0, 6)}`
  return { fullName: `AST ${label}`, email: `ast-${label}-${id}@example.com`, password: PASSWORD }
}
