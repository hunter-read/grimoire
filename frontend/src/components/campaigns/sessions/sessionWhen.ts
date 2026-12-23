import type { Schema } from '../../../api'
import { formatScheduleTime } from '../_scheduleShared'

export type GameSession = Schema<'GameSessionOut'>
type When = Pick<GameSession, 'session_date' | 'time_local' | 'starts_at'>

const pad = (n: number) => String(n).padStart(2, '0')

/** A date as YYYY-MM-DD on this device's calendar. */
export function localDate(d: Date): string {
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`
}

/**
 * When a session starts, where the reader is. Players of an open table are
 * often in different time zones, so a time with a known zone is shown in the
 * reader's own; one without is shown as it was written.
 */
export function formatWhen(session: When, now = new Date()): string | null {
  if (!session.session_date) return null
  const start = session.starts_at ? new Date(session.starts_at) : null
  const day = start ?? new Date(`${session.session_date}T00:00:00`)
  const date = day.toLocaleDateString(undefined, {
    weekday: 'short',
    month: 'short',
    day: 'numeric',
    ...(day.getFullYear() === now.getFullYear() ? {} : { year: 'numeric' }),
  })
  const time = start
    ? start.toLocaleTimeString(undefined, {
        hour: 'numeric',
        minute: '2-digit',
        timeZoneName: 'short',
      })
    : formatScheduleTime(session.time_local)
  return time ? `${date}, ${time}` : date
}

/** The session's date and time as this device's clock has them, for a form. */
export function whenHere(session: When): { date: string; time: string } {
  if (session.starts_at) {
    const start = new Date(session.starts_at)
    return { date: localDate(start), time: `${pad(start.getHours())}:${pad(start.getMinutes())}` }
  }
  return { date: session.session_date ?? '', time: session.time_local ?? '' }
}

/** Whether a scheduled session's day is over, so who came can be written down. */
export function isOverdue(
  session: When & Pick<GameSession, 'status'>,
  today = localDate(new Date())
): boolean {
  const { date } = whenHere(session)
  return session.status === 'scheduled' && !!date && date < today
}
