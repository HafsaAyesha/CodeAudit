import { readFileSync } from 'node:fs'
import { expect, test, testData } from '../../fixtures/test-fixtures.ts'

// Data-driven testing: one test body, many rows of data, read from JSON and CSV files in test-data/.
// Playwright makes a separate test for each row, so each shows up on its own in the report.

type InvalidLogin = { case: string; email: string; password: string; emailError: string | null; passwordError: string | null }
type WrongLogin = { case: string; email: string; password: string }

const invalidLogins: InvalidLogin[] = JSON.parse(readFileSync(testData('users/invalid-logins.json'), 'utf8'))
const wrongLogins: WrongLogin[] = JSON.parse(readFileSync(testData('users/wrong-credentials.json'), 'utf8'))
const passwordRows = readFileSync(testData('users/password-rules.csv'), 'utf8')
  .trim()
  .split(/\r?\n/) // Git on Windows may check the file out with \r\n line ends
  .slice(1) // skip the header row
  .map((line) => {
    const [password, length, letter, number] = line.split(',')
    return { password, length: length === 'true', letter: letter === 'true', number: number === 'true' }
  })

/** TC-DDT-01, TC-DDT-02 ...: one ID per row, in the order of the data files. */
const testId = (n: number) => `TC-DDT-${String(n).padStart(2, '0')}`

test.describe('Data-driven tests', { tag: '@regression' }, () => {
  test.use({ storageState: { cookies: [], origins: [] } })

  for (const [i, row] of invalidLogins.entries()) {
    test(`${testId(1 + i)}: login form rejects: ${row.case}`, async ({ loginPage, page }) => {
      await loginPage.goto()
      await loginPage.login(row.email, row.password)
      if (row.emailError) await expect(page.getByText(row.emailError)).toBeVisible()
      if (row.passwordError) await expect(page.getByText(row.passwordError)).toBeVisible()
      await expect(page).toHaveURL(/\/login$/)
    })
  }

  for (const [i, row] of wrongLogins.entries()) {
    test(`${testId(1 + invalidLogins.length + i)}: server refuses wrong credentials: ${row.case}`, async ({ loginPage }) => {
      await loginPage.goto()
      await loginPage.login(row.email, row.password)
      await expect(loginPage.errorAlert).toHaveText('Invalid email or password.')
    })
  }

  for (const [i, row] of passwordRows.entries()) {
    test(`${testId(1 + invalidLogins.length + wrongLogins.length + i)}: password checklist for "${row.password}"`, async ({ registerPage, page }) => {
      await registerPage.goto()
      await registerPage.passwordInput.fill(row.password)
      const checks = page.getByRole('list', { name: 'Password requirements' })
      const expectMet = async (label: string, met: boolean) => {
        const item = checks.getByRole('listitem').filter({ hasText: label })
        if (met) await expect(item).toHaveClass(/met/)
        else await expect(item).not.toHaveClass(/met/)
      }
      await expectMet('At least 8 characters', row.length)
      await expectMet('Contains a letter', row.letter)
      await expectMet('Contains a number', row.number)
    })
  }
})
