import { afterEach, describe, expect, it, vi } from 'vitest'
import { localDate } from './localDate'

describe('localDate', () => {
  afterEach(() => vi.unstubAllEnvs())

  it('writes the date with two-digit months and days', () => {
    expect(localDate(new Date(2026, 0, 9))).toBe('2026-01-09')
  })

  it.each([
    ['Pacific/Kiritimati', '2026-07-05'],
    ['Pacific/Pago_Pago', '2026-07-03'],
  ])('is the day it is in %s, not in UTC', (zone, expected) => {
    vi.stubEnv('TZ', zone)
    // 14 hours ahead it is already the next day; 11 behind, still the one before.
    expect(localDate(new Date('2026-07-04T10:30:00Z'))).toBe(expected)
  })
})
