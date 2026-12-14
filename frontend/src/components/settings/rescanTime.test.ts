import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { localScheduleToUtc, utcScheduleToLocal } from './rescanTime'

// Node re-reads TZ whenever it is assigned, so each test can sit in a zone.
const originalTz = process.env.TZ

const inZone = (tz: string) => {
  process.env.TZ = tz
}

beforeEach(() => {
  vi.useFakeTimers({ toFake: ['Date'] })
  // A Wednesday in January: Sydney on summer time, Los Angeles on standard.
  vi.setSystemTime(new Date('2026-01-14T12:00:00Z'))
})

afterEach(() => {
  vi.useRealTimers()
  if (originalTz === undefined) delete process.env.TZ
  else process.env.TZ = originalTz
})

describe('a weekly schedule across midnight', () => {
  it('moves to the UTC day before for a zone east of UTC', () => {
    inZone('Australia/Brisbane') // UTC+10, no summer time
    expect(localScheduleToUtc('08:00', 0)).toEqual({ hour: 22, minute: 0, weekday: 6 })
    expect(utcScheduleToLocal(22, 0, 6)).toEqual({ time: '08:00', weekday: 0 })
  })

  it('moves to the UTC day after for a zone west of UTC', () => {
    inZone('America/Los_Angeles') // UTC-8 in January
    expect(localScheduleToUtc('20:00', 6)).toEqual({ hour: 4, minute: 0, weekday: 0 })
    expect(utcScheduleToLocal(4, 0, 0)).toEqual({ time: '20:00', weekday: 6 })
  })

  it('keeps the day when the conversion stays inside it', () => {
    inZone('Europe/Berlin') // UTC+1 in January
    expect(localScheduleToUtc('12:30', 3)).toEqual({ hour: 11, minute: 30, weekday: 3 })
  })

  it('carries half-hour zones across midnight too', () => {
    inZone('Asia/Kolkata') // UTC+5:30
    expect(localScheduleToUtc('03:15', 2)).toEqual({ hour: 21, minute: 45, weekday: 1 })
  })
})

describe('every local weekday and time comes back as it was saved', () => {
  const zones = [
    'Pacific/Kiritimati', // UTC+14
    'Etc/GMT+12', // UTC-12
    'Asia/Kathmandu', // UTC+5:45
    'Europe/Berlin',
    'Australia/Sydney',
    'Asia/Kolkata',
    'UTC',
    'America/Los_Angeles',
    'Pacific/Honolulu', // UTC-10
  ]
  const times = ['00:00', '00:30', '08:00', '12:00', '21:59', '23:45']
  const moments = [
    '2026-01-14T12:00:00Z',
    // The local and UTC dates differ.
    '2026-01-14T23:30:00Z',
    // The weeks before summer time starts and ends, in the US and Europe.
    '2026-03-02T00:00:00Z',
    '2026-03-26T12:00:00Z',
    '2026-10-26T12:00:00Z',
    // And in Australia.
    '2026-03-30T12:00:00Z',
    '2026-09-28T12:00:00Z',
  ]

  it.each(zones)('in %s', (tz) => {
    inZone(tz)
    for (const now of moments) {
      vi.setSystemTime(new Date(now))
      for (let weekday = 0; weekday < 7; weekday++) {
        for (const time of times) {
          const utc = localScheduleToUtc(time, weekday)
          expect(utc.weekday).toBeGreaterThanOrEqual(0)
          expect(utc.weekday).toBeLessThanOrEqual(6)
          expect(utcScheduleToLocal(utc.hour, utc.minute, utc.weekday)).toEqual({
            time,
            weekday,
          })
        }
      }
    }
  })
})

describe('a daily schedule', () => {
  it('converts the time on its own when no weekday is given', () => {
    inZone('Australia/Brisbane')
    expect(localScheduleToUtc('08:00')).toMatchObject({ hour: 22, minute: 0 })
    expect(utcScheduleToLocal(22, 0).time).toBe('08:00')
  })
})
