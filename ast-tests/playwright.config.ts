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
// The signed-out tests made with the Playwright AI agents. They have their own project (number 5 below).
const AI_TESTS = /playwright-and-ai[\\/].*\.spec\.ts/
// Firefox and WebKit skip every AI test: the agents work in Chromium.
const NOT_CROSS_BROWSER_TESTS = [...NOT_BROWSER_TESTS, AI_TESTS, /tests[\\/]ai[\\/]/]

// PW_CHANNEL=chrome makes the Chromium-based projects use the installed Google Chrome instead of
// Playwright's Chromium. Unset, nothing changes. Firefox and WebKit have no such option.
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
    { name: 'setup', testMatch: /setup[\\/]auth\.setup\.ts/, use: CHROME_CHANNEL },

    // 2. Cross-browser: the same UI tests in Chromium, Firefox and WebKit (Safari's engine).
    //    Chromium also runs the AI tests, so the agents can use the "chromium" project for any seed.
    {
      name: 'chromium',
      use: { ...devices['Desktop Chrome'], ...CHROME_CHANNEL, storageState: AUTH_FILE },
      dependencies: ['setup'],
      testIgnore: NOT_BROWSER_TESTS,
      grepInvert: /@responsive/,
    },
    // The @visual tests are left out here because their baseline images exist only for Chromium.
    {
      name: 'firefox',
      use: { ...devices['Desktop Firefox'], storageState: AUTH_FILE },
      dependencies: ['setup'],
      testIgnore: NOT_CROSS_BROWSER_TESTS,
      grepInvert: /@responsive|@visual/,
    },
    {
      name: 'webkit',
      use: { ...devices['Desktop Safari'], storageState: AUTH_FILE },
      dependencies: ['setup'],
      testIgnore: NOT_CROSS_BROWSER_TESTS,
      grepInvert: /@responsive|@visual/,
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
    { name: 'api', testMatch: /tests[\\/]api[\\/].*\.spec\.ts/, use: CHROME_CHANNEL },

    // 5. Playwright and AI: the signed-out AI tests on their own, with no login step first.
    { name: 'ai', testMatch: AI_TESTS, use: { ...devices['Desktop Chrome'], ...CHROME_CHANNEL } },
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
