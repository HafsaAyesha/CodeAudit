import { defineConfig, devices } from '@playwright/test'

// AST lab test framework for CodeAudit.
// The app under test is the real CodeAudit frontend (started below) talking to the
// real backend on port 18000 (see README.md for how to start it).

const APP_URL = 'http://127.0.0.1:4174'
const DUMMY_API_URL = 'http://127.0.0.1:4599'
const AUTH_FILE = '.auth/user.json'

// All lab topics are in tests/fundamentals/, one numbered file per topic (see README.md).
// The API tests never need a browser window, so the browser projects skip them.
const API_TESTS = /16-api-testing-.*\.spec\.ts/
// The tests made with the Playwright AI agents have their own project (number 5 below).
const AI_TESTS = /playwright-and-ai[\\/].*\.spec\.ts/

// PW_CHANNEL=chrome makes the Chromium-based projects use the installed Google Chrome instead of
// Playwright's Chromium, for machines Playwright ships no browsers for (macOS 12). Unset, nothing
// changes. Firefox and WebKit have no such fallback.
const CHROME_CHANNEL = process.env.PW_CHANNEL ? { channel: process.env.PW_CHANNEL } : {}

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
    { name: 'setup', testMatch: /00-login-once\.setup\.ts/, use: CHROME_CHANNEL },

    // 2. Cross-browser: the same UI tests in Chromium, Firefox and WebKit (Safari's engine).
    {
      name: 'chromium',
      use: { ...devices['Desktop Chrome'], ...CHROME_CHANNEL, storageState: AUTH_FILE },
      dependencies: ['setup'],
      testIgnore: [API_TESTS, AI_TESTS],
      grepInvert: /@responsive/,
    },
    {
      name: 'firefox',
      use: { ...devices['Desktop Firefox'], storageState: AUTH_FILE },
      dependencies: ['setup'],
      testIgnore: [API_TESTS, AI_TESTS],
      grepInvert: /@responsive/,
    },
    {
      name: 'webkit',
      use: { ...devices['Desktop Safari'], storageState: AUTH_FILE },
      dependencies: ['setup'],
      testIgnore: [API_TESTS, AI_TESTS],
      grepInvert: /@responsive/,
    },

    // 3. Responsive: only the @responsive tests, on a phone and a tablet.
    {
      name: 'mobile',
      use: { ...devices['Pixel 7'], ...CHROME_CHANNEL, storageState: AUTH_FILE },
      dependencies: ['setup'],
      grep: /@responsive/,
    },
    {
      name: 'tablet',
      use: { ...devices['iPad Mini'], browserName: 'chromium', ...CHROME_CHANNEL, storageState: AUTH_FILE },
      dependencies: ['setup'],
      grep: /@responsive/,
    },

    // 4. API tests: no browser, just HTTP requests.
    { name: 'api', testMatch: API_TESTS, use: CHROME_CHANNEL },

    // 5. Playwright and AI: signed-out tests with no login step, so the agents (and these tests)
    //    also work when the backend is not running.
    { name: 'ai', testMatch: AI_TESTS, use: { ...devices['Desktop Chrome'], ...CHROME_CHANNEL } },
  ],

  // Playwright starts both servers before the tests and stops them afterwards.
  webServer: [
    {
      // The real CodeAudit frontend. Its /api calls are proxied to the backend on 18000.
      command: 'npm --prefix ../frontend run dev -- --host 127.0.0.1 --port 4174 --strictPort --bypass-lock',
      url: APP_URL,
      // AST_BACKEND_URL lets the tests run inside Docker (for example on older macOS).
      env: { VITE_API_PROXY: process.env.AST_BACKEND_URL ?? 'http://127.0.0.1:18000' },
      reuseExistingServer: !process.env.CI,
      timeout: 60_000,
    },
    {
      // A small dummy API used for the PATCH tests (CodeAudit has no PATCH endpoint).
      command: 'node dummy-api/server.mjs',
      url: `${DUMMY_API_URL}/health`,
      reuseExistingServer: !process.env.CI,
      timeout: 15_000,
    },
  ],
})
