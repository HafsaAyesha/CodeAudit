import { expect, test } from '@playwright/test'

// Recorded with Playwright Codegen: `npx playwright codegen http://127.0.0.1:4174/login`
// (see 08-codegen-how-to-record.md in this folder). Codegen writes plain steps like these, without page objects.
// Placeholder: replace it with your own recording.
test.use({ storageState: { cookies: [], origins: [] } })

test('codegen: wrong password, then open the sign-up and forgot-password pages', { tag: '@codegen' }, async ({ page }) => {
  await page.goto('http://127.0.0.1:4174/login')
  await page.getByLabel('Email').click()
  await page.getByLabel('Email').fill('codegen@example.com')
  await page.getByLabel('Password').click()
  await page.getByLabel('Password').fill('Wrong12345')
  await page.getByRole('button', { name: 'Log In' }).click()
  await expect(page.getByRole('alert')).toContainText('Invalid email or password.')
  await page.getByRole('link', { name: 'Forgot password?' }).click()
  await expect(page.getByRole('heading')).toContainText('Reset your password')
  await page.goto('http://127.0.0.1:4174/login')
  await page.getByRole('link', { name: 'Create an account' }).click()
  await expect(page.getByRole('heading', { name: 'Create your CodeAudit account' })).toBeVisible()
})
