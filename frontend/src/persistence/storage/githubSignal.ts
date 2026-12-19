const GITHUB_DONE_KEY = 'codeaudit.github-connected'

/** Tells other CodeAudit tabs that GitHub authorization finished in this one. */
export function announceGitHubConnected(): void {
  localStorage.setItem(GITHUB_DONE_KEY, String(Date.now()))
}

/** Calls `onDone` when another tab announces a finished GitHub authorization. */
export function onGitHubConnectedElsewhere(onDone: () => void): () => void {
  const listener = (e: StorageEvent) => {
    if (e.key === GITHUB_DONE_KEY) onDone()
  }
  window.addEventListener('storage', listener)
  return () => window.removeEventListener('storage', listener)
}
