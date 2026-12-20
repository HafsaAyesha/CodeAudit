// Module 1 business rule FR1.3: the password checklist. Moved from src/business/rules/password.test.ts.
import { describe, expect, it } from 'vitest'
import { passwordChecks } from '../../../src/business/rules/password'

const met = (pw: string, current?: string) => passwordChecks(pw, current).map((c) => c.met)

describe('passwordChecks (FR1.3)', () => {
  it('marks each rule separately', () => {
    expect(met('')).toEqual([false, false, false])
    expect(met('abcdefgh')).toEqual([true, true, false])
    expect(met('12345678')).toEqual([true, false, true])
    expect(met('abc1')).toEqual([false, true, true])
    expect(met('abcd1234')).toEqual([true, true, true])
  })
  it('adds the differ-from-current rule only when a current password is given', () => {
    expect(passwordChecks('abcd1234')).toHaveLength(3)
    expect(met('abcd1234', 'abcd1234')[3]).toBe(false)
    expect(met('abcd12345', 'abcd1234')[3]).toBe(true)
  })
})
