import { dirname, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

/** Committed test repositories (see fixtures/README.md for their exact contents). */
export function fixture(name: string): string {
  return resolve(dirname(fileURLToPath(import.meta.url)), '../fixtures', name)
}

/** What a real scan of sample-repo-v1.zip reports, checked against the real analysers. */
export const EXPECTED = {
  unsafeEval: { rule: 'CA-SEC-001', name: 'Unsafe code execution', location: 'app/a.py:2' },
  bareExcept: { rule: 'CA-REL-001', name: 'Bare except', location: 'app/b.py:4' },
}
