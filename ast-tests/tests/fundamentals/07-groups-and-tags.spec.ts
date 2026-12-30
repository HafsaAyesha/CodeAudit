import { expect, test } from '../../fixtures/test-fixtures.ts'

// Test groups and tags. test.describe() groups tests; tags choose which ones to run:
//   npm run test:smoke        only @smoke
//   npm run test:regression   only @regression
// A test also gets the tags of every group around it.
test.describe('Groups and tags', { tag: '@regression' }, () => {
  test.use({ storageState: { cookies: [], origins: [] } })

  test.describe('login page', () => {
    test('has a login form', { tag: '@smoke' }, async ({ loginPage }) => {
      await loginPage.goto()
      await expect(loginPage.loginButton).toBeVisible()
      // Its own tag plus the tag of the outer group.
      expect(test.info().tags).toEqual(expect.arrayContaining(['@regression', '@smoke']))
    })
  })

  test.describe('sign-up page', () => {
    test('opens from the login page', async ({ page, loginPage }) => {
      await loginPage.goto()
      await loginPage.createAccountLink.click()
      await expect(page).toHaveURL(/\/register$/)
      expect(test.info().tags).not.toContain('@smoke') // runs in regression only
    })
  })
})
