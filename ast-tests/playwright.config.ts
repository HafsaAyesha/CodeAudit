import { defineConfig, devices } from '@playwright/test'

// AST lab test framework for CodeAudit.
// The app under test is the real CodeAudit frontend (started below). By default it talks to the
// mock backend in mock-backend/, so only Node.js is needed: no Docker, Python or database.
// Set AST_BACKEND_URL (and AST_API_LOG) to run the same tests against the real backend.

const APP_URL = 'http://127.0.0.1:4174'
const DUMMY_API_URL = 'http://127.0.0.1:4599'
const MOCK_BACKEND_URL = 'http://127.0.0.1:4600'
const BACKEND_URL = process.env.AST_BACKEND_URL ?? MOCK_BACKEND_URL
const AUTH_FILE = '.auth/user.json'

// Tests are grouped in one folder per topic under tests/ (see README.md).
// The api/ and setup/ folders never need a browser window, so the browser projects skip them.
const NOT_BROWSER_TESTS = [/tests[\\/]api[\\/]/, /tests[\\/]setup[\\/]/]

export default defineConfig({
  testDir: './tests',
  timeout: 60_000,
  expect: { timeout: 10_000 },
  fullyParallel: false,
  workers: 1,
  retries: process.env.CI ? 1 : 0,

  // HTML report (plus a short list in the terminal).
  reporter: [['list'], ['html', { open: 'never', outputFolder: 'playwright-report' }]],

  use: {
    baseURL: APP_URL,
    // Evidence of every run: a screenshot at the end of each test, a video, and a trace on retry.
    screenshot: 'on',
    video: 'on',
    trace: 'on-first-retry',
  },

  projects: [
    // 1. Logs in once and saves the session (cookies) to .auth/user.json.
    { name: 'setup', testMatch: /setup[\\/]auth\.setup\.ts/ },

    // 2. Chrome runs every UI test.
    {
      name: 'chromium',
      use: { ...devices['Desktop Chrome'], storageState: AUTH_FILE },
      dependencies: ['setup'],
      testIgnore: NOT_BROWSER_TESTS,
      grepInvert: /@responsive/,
    },
    // Cross-browser: the tests tagged @cross-browser also run in Firefox.
    {
      name: 'firefox',
      use: { ...devices['Desktop Firefox'], storageState: AUTH_FILE },
      dependencies: ['setup'],
      testIgnore: NOT_BROWSER_TESTS,
      grep: /@cross-browser/,
    },

    // 3. Responsive: only the @responsive tests, on a phone and a tablet.
    {
      name: 'mobile',
      use: { ...devices['Pixel 7'], storageState: AUTH_FILE },
      dependencies: ['setup'],
      grep: /@responsive/,
    },
    {
      name: 'tablet',
      use: { ...devices['iPad Mini'], browserName: 'chromium', storageState: AUTH_FILE },
      dependencies: ['setup'],
      grep: /@responsive/,
    },

    // 4. API tests: no browser, just HTTP requests.
    { name: 'api', testMatch: /tests[\\/]api[\\/].*\.spec\.ts/ },
  ],

  // Playwright starts these servers before the tests and stops them afterwards.
  webServer: [
    {
      // The real CodeAudit frontend. Its /api calls go to the backend chosen above.
      cwd: '../frontend',
      command: 'npm run dev -- --host 127.0.0.1 --port 4174 --strictPort --bypass-lock',
      url: APP_URL,
      env: { VITE_API_PROXY: BACKEND_URL },
      reuseExistingServer: !process.env.CI,
      timeout: 120_000,
    },
    {
      // A small dummy API used for the PATCH tests (CodeAudit has no PATCH endpoint).
      command: 'node dummy-api/server.mjs',
      url: `${DUMMY_API_URL}/health`,
      reuseExistingServer: !process.env.CI,
      timeout: 15_000,
    },
    // The mock backend, unless the tests run against a real one.
    ...(process.env.AST_BACKEND_URL
      ? []
      : [
          {
            command: 'node mock-backend/server.mjs',
            url: `${MOCK_BACKEND_URL}/health`,
            reuseExistingServer: !process.env.CI,
            timeout: 15_000,
          },
        ]),
  ],
})
