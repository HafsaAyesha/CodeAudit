import { defineConfig, devices } from '@playwright/test'
import { E2E_API_URL, E2E_FRONTEND_PORT, E2E_FRONTEND_URL } from './tests/e2e/support/env.ts'

// End-to-end tests run the real frontend against the isolated backend stack in
// docker-compose.e2e.yml (docs/testing/e2e.md). Start it first with `npm run e2e:up`.
export default defineConfig({
  testDir: './tests/e2e',
  globalSetup: './tests/e2e/global-setup.ts',
  // Sequential for now: one worker, files and tests in order.
  fullyParallel: false,
  workers: 1,
  forbidOnly: Boolean(process.env.CI),
  retries: 0,
  timeout: 60_000,
  expect: { timeout: 10_000 },
  reporter: [['list'], ['html', { open: 'never', outputFolder: 'playwright-report' }]],
  outputDir: 'test-results',
  use: {
    baseURL: E2E_FRONTEND_URL,
    trace: 'retain-on-failure',
    screenshot: 'only-on-failure',
    video: 'retain-on-failure',
  },
  projects: [
    {
      name: 'chromium',
      // PW_CHANNEL=chrome uses the installed Google Chrome instead of Playwright's Chromium,
      // for machines Playwright ships no browsers for (macOS 12). Unset, nothing changes.
      use: {
        ...devices['Desktop Chrome'],
        ...(process.env.PW_CHANNEL ? { channel: process.env.PW_CHANNEL } : {}),
      },
    },
  ],
  webServer: {
    // --bypass-lock: Vite 8 refuses a second dev server for the same project, which would block
    // these tests while a developer's own `npm run dev` runs (or one from the previous run is still
    // exiting). --strictPort and reuseExistingServer: false still keep this server on 4173 only.
    command: `npm run dev -- --host 127.0.0.1 --port ${E2E_FRONTEND_PORT} --strictPort --bypass-lock`,
    url: E2E_FRONTEND_URL,
    // Never reuse a server already on the port: it could be proxying to another backend.
    reuseExistingServer: false,
    env: { VITE_API_PROXY: E2E_API_URL },
    timeout: 60_000,
  },
})
