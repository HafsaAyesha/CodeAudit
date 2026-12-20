import { expect, test } from '@playwright/test'
import { loginViaUi, registerViaUi } from '../support/ui.ts'
import { uniqueUser } from '../support/users.ts'

// E2E-01: register, log in (wrong password first), log out, protected pages need a session.
test('E2E-01 a new user registers, logs in, logs out and is kept out of protected pages', async ({ page }) => {
  const user = uniqueUser('auth')

  await test.step('a signed-out visitor is sent from Projects to Log In', async () => {
    await page.goto('/projects')
    await expect(page).toHaveURL(/\/login$/)
    await expect(page.getByRole('heading', { name: 'Log in to CodeAudit' })).toBeVisible()
  })

  await test.step('register through the form', async () => {
    await registerViaUi(page, user)
  })

  await test.step('a wrong password is refused with the generic message', async () => {
    await page.getByLabel('Email').fill(user.email)
    await page.getByLabel('Password').fill('Wrong12345')
    await page.getByRole('button', { name: 'Log In' }).click()
    await expect(page.getByRole('alert')).toHaveText('Invalid email or password.')
    await expect(page).toHaveURL(/\/login$/)
    expect((await page.request.get('/api/me')).status()).toBe(401)
  })

  await test.step('the right password opens the empty Projects page', async () => {
    await loginViaUi(page, user)
    await expect(page).toHaveURL(/\/projects$/)
    await expect(page.getByText('You have no projects yet')).toBeVisible()
    await expect(page.getByText(user.fullName)).toBeVisible()
    const me = await page.request.get('/api/me')
    expect(me.status()).toBe(200)
    expect(await me.json()).toMatchObject({ full_name: user.fullName, email: user.email })
  })

  await test.step('logging out asks for confirmation and ends the session', async () => {
    await page.getByRole('button', { name: 'Log Out' }).click()
    const confirm = page.getByRole('alertdialog', { name: 'Log out of CodeAudit?' })
    await expect(confirm).toBeVisible()
    await confirm.getByRole('button', { name: 'Log Out' }).click()
    await expect(page.getByRole('heading', { name: 'Log in to CodeAudit' })).toBeVisible()
    expect((await page.request.get('/api/me')).status()).toBe(401)
  })

  await test.step('protected pages send the signed-out user back to Log In', async () => {
    for (const path of ['/projects', '/settings/profile']) {
      await page.goto(path)
      await expect(page).toHaveURL(/\/login$/)
      await expect(page.getByRole('heading', { name: 'Log in to CodeAudit' })).toBeVisible()
    }
  })
})
