import { expect, type Page } from '@playwright/test'
import { emailedCode } from './email.ts'

type User = { fullName: string; email: string; password: string }

export async function registerViaUi(page: Page, user: User) {
  await page.goto('/register')
  await page.getByLabel('Full Name').fill(user.fullName)
  await page.getByLabel('Email').fill(user.email)
  await page.getByLabel('Password', { exact: true }).fill(user.password)
  await page.getByLabel('Confirm Password').fill(user.password)
  await page.getByRole('button', { name: 'Create Account' }).click()
  // Sign-up now ends with the emailed 6-digit code (email verification), then Log In.
  await expect(page).toHaveURL(/\/verify-email$/)
  await expect(page.getByRole('heading', { name: 'Verify your email' })).toBeVisible()
  await page.getByLabel('Verification Code').fill(await emailedCode(user.email))
  await page.getByRole('button', { name: 'Verify Email' }).click()
  await expect(page).toHaveURL(/\/login$/)
  await expect(page.getByText('Email verified. Please log in.')).toBeVisible()
}

export async function loginViaUi(page: Page, user: Pick<User, 'email' | 'password'>) {
  if (!page.url().endsWith('/login')) await page.goto('/login')
  await page.getByLabel('Email').fill(user.email)
  await page.getByLabel('Password').fill(user.password)
  await page.getByRole('button', { name: 'Log In' }).click()
  await expect(page.getByRole('heading', { name: 'Projects', exact: true })).toBeVisible()
}

/** The project's left-hand navigation (Dashboard, Findings, Scans, Settings). */
export function projectNav(page: Page, name: 'Dashboard' | 'Findings' | 'Scans' | 'Settings') {
  return page.getByRole('navigation').getByRole('link', { name, exact: true })
}

/** A row of the findings table, found by the location text the table shows (file:line). */
export function findingRow(page: Page, rule: string, location: string) {
  return page.getByRole('row').filter({ hasText: rule }).filter({ hasText: location })
}

/**
 * Starts a full scan from the project header with the dialog's default analysers and waits for the
 * real worker to finish it. Expects to be on a project page; ends on that scan's Current tab.
 */
export async function startFullScanViaUi(page: Page, scanNumber: number, timeout: number) {
  await page.getByRole('button', { name: 'Start Scan' }).first().click()
  const dialog = page.getByRole('dialog')
  await expect(dialog.getByRole('checkbox', { name: /Static Analysis/ })).toBeChecked()
  await dialog.getByRole('button', { name: 'Start Scan' }).click()
  await expect(page.getByRole('heading', { name: new RegExp(`Scan #${scanNumber} · Full`) })).toBeVisible()
  await expect(page.getByText('Completed', { exact: true }).first()).toBeVisible({ timeout })
}
