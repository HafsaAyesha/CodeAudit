import { expect, test } from '../../fixtures/test-fixtures.ts'

// HTML test reporting. The reporter is set in playwright.config.ts; open it with: npm run report
// This test shows what can be added to a test's page in the report: steps, a note and attachments.
test.describe('HTML report', { tag: '@regression' }, () => {
  test.use({ storageState: { cookies: [], origins: [] } })

  test('steps, a note and attachments appear in the report', async ({ page, loginPage }, testInfo) => {
    testInfo.annotations.push({ type: 'topic', description: 'Playwright HTML Test Reporting' })

    await test.step('open the login page', async () => {
      await loginPage.goto()
    })

    await test.step('attach a screenshot and some text', async () => {
      await testInfo.attach('login page', { body: await page.screenshot(), contentType: 'image/png' })
      await testInfo.attach('page address', { body: page.url(), contentType: 'text/plain' })
    })

    expect(testInfo.attachments.map((a) => a.name)).toEqual(expect.arrayContaining(['login page', 'page address']))
  })
})
