/** FR1.3: a password has at least 8 characters, including letters and numbers. FR3.x adds that a
 * new password must differ from the current one. Each check says whether `password` meets it. */
export type PasswordCheck = { label: string; met: boolean }

export function passwordChecks(password: string, current?: string): PasswordCheck[] {
  const checks = [
    { label: 'At least 8 characters', met: password.length >= 8 },
    { label: 'Contains a letter', met: /[A-Za-z]/.test(password) },
    { label: 'Contains a number', met: /\d/.test(password) },
  ]
  if (current !== undefined)
    checks.push({ label: 'Different from your current password', met: password.length > 0 && password !== current })
  return checks
}
