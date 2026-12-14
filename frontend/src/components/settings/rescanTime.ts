// Schedules are stored in UTC: an hour, a minute and, for a weekly one, a
// weekday (0 = Monday … 6 = Sunday). The settings show and take them in the
// browser's own time zone. The day moves with the time: 08:00 on Monday in
// UTC+10 is 22:00 on Sunday in UTC.

/** A schedule's time and weekday, in one time zone. */
export interface ScheduleTime {
  hour: number
  minute: number
  weekday: number
}

// JavaScript's getDay() counts from Sunday; schedules count from Monday.
const fromSunday = (day: number) => (day + 6) % 7

const hhmm = (hour: number, minute: number) =>
  `${String(hour).padStart(2, '0')}:${String(minute).padStart(2, '0')}`

/** The local "HH:MM" and weekday a UTC schedule falls on. */
export function utcScheduleToLocal(
  utcHour: number,
  utcMinute: number,
  utcWeekday = 0
): { time: string; weekday: number } {
  const d = new Date()
  d.setUTCDate(d.getUTCDate() + ((utcWeekday - fromSunday(d.getUTCDay()) + 7) % 7))
  d.setUTCHours(utcHour, utcMinute, 0, 0)
  return { time: hhmm(d.getHours(), d.getMinutes()), weekday: fromSunday(d.getDay()) }
}

/** The UTC hour, minute and weekday of a local "HH:MM" on a local weekday. */
export function localScheduleToUtc(timeStr: string, weekday = 0): ScheduleTime {
  const [h, m] = timeStr.split(':').map(Number)
  const d = new Date()
  d.setDate(d.getDate() + ((weekday - fromSunday(d.getDay()) + 7) % 7))
  d.setHours(h, m, 0, 0)
  return { hour: d.getUTCHours(), minute: d.getUTCMinutes(), weekday: fromSunday(d.getUTCDay()) }
}
