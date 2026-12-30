import { expect, test } from '../../fixtures/test-fixtures.ts'

// Cross-browser testing. The chromium, firefox and webkit projects in playwright.config.ts run
// every UI test in this folder three times. This file checks the basics in each browser. Run it with:
//   npx playwright test 18-cross-browser
test.describe('Cross-browser', { tag: '@regression' }, () => {
  test.use({ storageState: { cookies: [], origins: [] } })

  test('runs in the browser named by the project', async ({ browserName }, testInfo) => {
    expect(browserName).toBe(testInfo.project.name)
  })

  test('the login form works the same in every browser', async ({ loginPage }) => {
    await loginPage.goto()
    await loginPage.login('someone@example.com', 'Wrong12345')
    await expect(loginPage.errorAlert).toHaveText('Invalid email or password.')
  })
})
