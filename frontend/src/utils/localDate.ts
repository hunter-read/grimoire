const pad = (n: number) => String(n).padStart(2, '0')

/** A date as YYYY-MM-DD on this device's calendar, not UTC's. */
export function localDate(d: Date): string {
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`
}
