import { execFileSync } from 'node:child_process'
import { readFileSync } from 'node:fs'

/**
 * CodeAudit emails a 6-digit code at sign-up. In the test stack email is switched off, so the
 * backend writes each email to its log instead. This reads the newest code sent to `email`.
 *
 * - If AST_API_LOG is set, it reads that log file (backend started by hand).
 * - Otherwise it reads the logs of the Docker test stack (docker-compose.e2e.yml).
 */
function backendLog(): string {
  if (process.env.AST_API_LOG) return readFileSync(process.env.AST_API_LOG, 'utf8')
  return execFileSync(
    'docker',
    ['compose', '-p', 'codeaudit-e2e', '-f', '../docker-compose.e2e.yml', 'logs', '--no-log-prefix', 'e2e-api'],
    { encoding: 'utf8', maxBuffer: 64 * 1024 * 1024 },
  )
}

export async function verificationCode(email: string): Promise<string> {
  for (let attempt = 0; attempt < 40; attempt++) {
    const blocks = backendLog().split(`Email to ${email}\n`)
    const code = /verification code is (\d{6})/.exec(blocks[blocks.length - 1])?.[1]
    if (blocks.length > 1 && code) return code
    await new Promise((resolve) => setTimeout(resolve, 250))
  }
  throw new Error(`No verification code found for ${email}`)
}
