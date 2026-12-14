// Schedules are stored in UTC: an hour, a minute and, for a weekly one, a
// weekday (0 = Monday … 6 = Sunday). The settings show and take them in the
// browser's own time zone. The day moves with the time: 08:00 on Monday in
// UTC+10 is 22:00 on Sunday in UTC.
//
// Both directions shift by the same offset - the browser's offset from UTC
// now - so a schedule saved and loaded again reads back exactly as it was set.
// The server keeps the UTC time, so a local time can still move by an hour
// when summer time starts or ends, as it always has.

/** A schedule's time and weekday, in one time zone. */
export interface ScheduleTime {
  hour: number
  minute: number
  weekday: number
}

const MINUTES_PER_DAY = 24 * 60
const MINUTES_PER_WEEK = 7 * MINUTES_PER_DAY

/** ``weekday``, ``hour`` and ``minute`` moved by ``shift`` minutes, round the week. */
function shifted(weekday: number, hour: number, minute: number, shift: number): ScheduleTime {
  const total =
    (((weekday * MINUTES_PER_DAY + hour * 60 + minute + shift) % MINUTES_PER_WEEK) +
      MINUTES_PER_WEEK) %
    MINUTES_PER_WEEK
  return {
    weekday: Math.floor(total / MINUTES_PER_DAY),
    hour: Math.floor((total % MINUTES_PER_DAY) / 60),
    minute: total % 60,
  }
}

const hhmm = (hour: number, minute: number) =>
  `${String(hour).padStart(2, '0')}:${String(minute).padStart(2, '0')}`

/** The local "HH:MM" and weekday a UTC schedule falls on. */
export function utcScheduleToLocal(
  utcHour: number,
  utcMinute: number,
  utcWeekday = 0
): { time: string; weekday: number } {
  // getTimezoneOffset() is UTC minus local, in minutes.
  const local = shifted(utcWeekday, utcHour, utcMinute, -new Date().getTimezoneOffset())
  return { time: hhmm(local.hour, local.minute), weekday: local.weekday }
}

/** The UTC hour, minute and weekday of a local "HH:MM" on a local weekday. */
export function localScheduleToUtc(timeStr: string, weekday = 0): ScheduleTime {
  const [h, m] = timeStr.split(':').map(Number)
  return shifted(weekday, h, m, new Date().getTimezoneOffset())
}
