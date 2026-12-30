import { readFileSync } from 'node:fs'

const MOCK_BACKEND_URL = 'http://127.0.0.1:4600'

/**
 * CodeAudit emails a 6-digit code at sign-up. This reads the newest code sent to `email`.
 *
 * - Normally the mock backend (mock-backend/server.mjs) hands it over.
 * - With the real backend (AST_BACKEND_URL is set) email is switched off and the backend writes
 *   each email to its log instead, so the code is read from the log file named in AST_API_LOG.
 */
async function readCode(email: string): Promise<string | undefined> {
  if (!process.env.AST_BACKEND_URL) {
    const response = await fetch(`${MOCK_BACKEND_URL}/test/verification-code?email=${encodeURIComponent(email)}`)
    return ((await response.json()) as { code: string | null }).code ?? undefined
  }
  if (!process.env.AST_API_LOG) throw new Error('With AST_BACKEND_URL, also set AST_API_LOG to the log file of the backend.')
  const blocks = readFileSync(process.env.AST_API_LOG, 'utf8').split(new RegExp(`Email to ${email.replaceAll('.', '\\.')}\\r?\\n`))
  return blocks.length > 1 ? /verification code is (\d{6})/.exec(blocks[blocks.length - 1])?.[1] : undefined
}

export async function verificationCode(email: string): Promise<string> {
  for (let attempt = 0; attempt < 40; attempt++) {
    const code = await readCode(email)
    if (code) return code
    await new Promise((resolve) => setTimeout(resolve, 250))
  }
  throw new Error(`No verification code found for ${email}`)
}
