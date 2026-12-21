import { defineConfig } from '@playwright/test'

// Separate from ../../playwright.config.ts: no browser, no CodeAudit stack, no global setup.
// It starts only the dummy API in server.mjs. Run with: npm run test:dummy-api
const PORT = 4599

export default defineConfig({
  testDir: '.',
  reporter: [['list'], ['html', { open: 'never', outputFolder: '../../playwright-report-dummy-api' }]],
  outputDir: '../../test-results-dummy-api',
  workers: 1,
  use: { baseURL: `http://127.0.0.1:${PORT}` },
  webServer: {
    command: 'node server.mjs',
    url: `http://127.0.0.1:${PORT}/health`,
    env: { DUMMY_API_PORT: String(PORT) },
    reuseExistingServer: false,
    timeout: 15_000,
  },
})
