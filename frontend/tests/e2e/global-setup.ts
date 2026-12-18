import { execFileSync } from 'node:child_process'
import {
  E2E_API_URL,
  E2E_COMPOSE_FILE,
  E2E_COMPOSE_PROJECT,
  E2E_DATABASE,
} from './support/env.ts'

/** The query each backend service runs through its own configured connection. */
const WHICH_DB = [
  'from sqlalchemy import text',
  'from app.persistence.database.session import get_engine',
  'from app.core.config import get_settings',
  'from urllib.parse import urlsplit',
  'e = get_engine()',
  'c = e.connect()',
  'print(c.execute(text("select current_database()")).scalar(), urlsplit(get_settings().redis_url).hostname)',
].join('; ')

function compose(...args: string[]): string {
  return execFileSync(
    'docker',
    ['compose', '-p', E2E_COMPOSE_PROJECT, '-f', E2E_COMPOSE_FILE, ...args],
    { encoding: 'utf8', stdio: ['ignore', 'pipe', 'pipe'] },
  ).trim()
}

function fail(message: string): never {
  throw new Error(`E2E safety check failed: ${message}\nStart the stack with: npm run e2e:up`)
}

/**
 * Runs before any test. The suite refuses to start unless the isolated codeaudit-e2e stack is
 * up and both the API and the worker are connected to the codeaudit_e2e database and the E2E
 * Redis. It reads only; it never changes or resets anything.
 */
export default async function globalSetup() {
  let ready: Response
  try {
    ready = await fetch(`${E2E_API_URL}/api/health/ready`)
  } catch {
    fail(`the E2E API is not reachable at ${E2E_API_URL}.`)
  }
  if (!ready.ok) fail(`${E2E_API_URL}/api/health/ready answered ${ready.status}.`)

  for (const service of ['e2e-api', 'e2e-worker']) {
    let out: string
    try {
      out = compose('exec', '-T', service, 'python', '-c', WHICH_DB)
    } catch (err) {
      fail(`could not ask ${service} in project ${E2E_COMPOSE_PROJECT} for its database (${String(err)}).`)
    }
    const [database, redisHost] = out.split(/\s+/).slice(-2)
    if (database !== E2E_DATABASE) fail(`${service} is connected to "${database}", not "${E2E_DATABASE}".`)
    if (redisHost !== 'e2e-redis') fail(`${service} uses Redis at "${redisHost}", not "e2e-redis".`)
  }
}
