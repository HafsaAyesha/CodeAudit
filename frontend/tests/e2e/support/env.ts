import { dirname, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

/** Where the isolated E2E stack (docker-compose.e2e.yml) listens. Fixed on purpose: the tests
 * never take a backend address from the environment, so they cannot reach another stack. */
export const E2E_API_URL = 'http://127.0.0.1:18000'
export const E2E_FRONTEND_PORT = 4173
export const E2E_FRONTEND_URL = `http://127.0.0.1:${E2E_FRONTEND_PORT}`
export const E2E_DATABASE = 'codeaudit_e2e'
export const E2E_COMPOSE_PROJECT = 'codeaudit-e2e'
export const E2E_COMPOSE_FILE = resolve(
  dirname(fileURLToPath(import.meta.url)),
  '../../../../docker-compose.e2e.yml',
)
