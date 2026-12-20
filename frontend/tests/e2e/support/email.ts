import { execFileSync } from 'node:child_process'
import { E2E_COMPOSE_FILE, E2E_COMPOSE_PROJECT } from './env.ts'

/**
 * The 6-digit verification code emailed to `email` at sign-up. SMTP is switched off in the E2E
 * stack, so the API (ENVIRONMENT=development) writes each email to its log instead
 * (app/persistence/email/smtp.py). This reads the log of the e2e-api service of the
 * codeaudit-e2e project only, and takes the newest code sent to this address.
 */
export async function emailedCode(email: string, timeoutMs = 10_000): Promise<string> {
  const deadline = Date.now() + timeoutMs
  for (;;) {
    const log = execFileSync(
      'docker',
      ['compose', '-p', E2E_COMPOSE_PROJECT, '-f', E2E_COMPOSE_FILE, 'logs', '--no-log-prefix', 'e2e-api'],
      { encoding: 'utf8', stdio: ['ignore', 'pipe', 'pipe'], maxBuffer: 64 * 1024 * 1024 },
    )
    const blocks = log.split(`Email to ${email}\n`).slice(1)
    const code = blocks.length ? /verification code is (\d{6})/.exec(blocks[blocks.length - 1])?.[1] : undefined
    if (code) return code
    if (Date.now() > deadline) throw new Error(`No verification code was logged for ${email}.`)
    await new Promise((r) => setTimeout(r, 250))
  }
}
