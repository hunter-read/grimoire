import { describe, it, expect } from 'vitest'
import { formatWhen, isOverdue, localDate, whenHere } from './sessionWhen'

const at = (iso: string) => new Date(iso)
const when = (over = {}) => ({
  session_date: null,
  time_local: null,
  starts_at: null,
  ...over,
})

describe('formatWhen', () => {
  const now = new Date(2026, 5, 1)

  it('has nothing to say without a date', () => {
    expect(formatWhen(when(), now)).toBeNull()
  })

  it('shows the moment in the reader’s own zone', () => {
    const iso = '2026-07-04T18:30:00Z'
    const text = formatWhen(
      when({ session_date: '2026-07-05', time_local: '03:30', starts_at: iso })
    )
    const hour = at(iso).toLocaleTimeString(undefined, { hour: 'numeric', minute: '2-digit' })
    expect(text).toContain(hour)
    expect(text).toContain(String(at(iso).getDate()))
  })

  it('shows a time with no zone as it was written, and the year when it is another one', () => {
    expect(formatWhen(when({ session_date: '2026-07-05', time_local: '19:30' }), now)).toMatch(
      /5.*07:30/
    )
    expect(formatWhen(when({ session_date: '2026-07-05' }), now)).not.toContain('2026')
    expect(formatWhen(when({ session_date: '2027-07-05' }), now)).toContain('2027')
  })
})

describe('whenHere', () => {
  it('reads the moment off this device’s clock', () => {
    const start = new Date(2026, 6, 4, 9, 5)
    expect(
      whenHere(
        when({ session_date: '2026-07-05', time_local: '03:05', starts_at: start.toISOString() })
      )
    ).toEqual({ date: '2026-07-04', time: '09:05' })
  })

  it('takes one with no zone as it is', () => {
    expect(whenHere(when({ session_date: '2026-07-05' }))).toEqual({ date: '2026-07-05', time: '' })
    expect(whenHere(when())).toEqual({ date: '', time: '' })
  })
})

describe('isOverdue', () => {
  it('is only for a scheduled session whose day is over', () => {
    const day = (session_date: string | null, status: 'scheduled' | 'proposed' = 'scheduled') => ({
      ...when({ session_date }),
      status,
    })
    expect(isOverdue(day('2026-07-04'), '2026-07-05')).toBe(true)
    expect(isOverdue(day('2026-07-05'), '2026-07-05')).toBe(false)
    expect(isOverdue(day('2026-07-04', 'proposed'), '2026-07-05')).toBe(false)
    expect(isOverdue(day(null), '2026-07-05')).toBe(false)
    // Its own calendar may already be a day behind or ahead of the reader's.
    const here = new Date(2026, 6, 5, 13).toISOString()
    expect(isOverdue({ ...day('2026-07-04'), starts_at: here }, '2026-07-05')).toBe(false)
    expect(isOverdue({ ...day('2026-07-06'), starts_at: here }, '2026-07-06')).toBe(true)
    expect(localDate(new Date(2026, 0, 9))).toBe('2026-01-09')
  })
})
