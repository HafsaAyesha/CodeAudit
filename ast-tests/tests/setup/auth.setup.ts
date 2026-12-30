import { mkdirSync, writeFileSync } from 'node:fs'
import { registerAndVerify } from '../../helpers/api.ts'
import { newUser } from '../../helpers/users.ts'
import { expect, test as setup } from '../../fixtures/test-fixtures.ts'

// Authentication and session management: log in ONCE through the UI and save the session
// (cookies) to .auth/user.json. The browser projects load that file (storageState in the
// config), so every other test starts already logged in.
setup('TC-SET-01: log in once and save the session', async ({ page, loginPage }) => {
  const user = newUser('session')
  await registerAndVerify(page.request, user)

  await loginPage.goto()
  await loginPage.login(user.email, user.password)
  await page.waitForURL('**/projects')
  await expect(page.getByText(user.fullName)).toBeVisible()

  mkdirSync('.auth', { recursive: true })
  await page.context().storageState({ path: '.auth/user.json' })
  writeFileSync('.auth/user-details.json', JSON.stringify(user))
})
