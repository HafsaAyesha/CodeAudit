import { existsSync } from 'node:fs'
import { expect, test } from '../../fixtures/test-fixtures.ts'

// Screenshots and video. playwright.config.ts already records both for every test
// (screenshot: 'on', video: 'on'). These tests also take screenshots by hand.
// All files are saved in test-results/.
test.describe('Screenshots and video recording', { tag: '@regression' }, () => {
  test.use({ storageState: { cookies: [], origins: [] } })

  test('screenshot of the full page and of one element', async ({ page, loginPage }, testInfo) => {
    await loginPage.goto()

    const fullPage = testInfo.outputPath('login-full-page.png')
    await page.screenshot({ path: fullPage, fullPage: true })
    expect(existsSync(fullPage)).toBe(true)

    const formOnly = testInfo.outputPath('login-form-only.png')
    await page.locator('form').screenshot({ path: formOnly })
    expect(existsSync(formOnly)).toBe(true)
  })

  test('a video of the test is being recorded', async ({ page, loginPage }) => {
    await loginPage.goto()
    await loginPage.emailInput.fill('video@example.com') // something to see in the video
    expect(page.video()).not.toBeNull()
  })
})
