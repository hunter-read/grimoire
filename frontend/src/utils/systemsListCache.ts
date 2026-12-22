import type { SystemRow } from './systemRows'

// The Library's and the Armory's lists as last loaded, so coming back to one
// shows it at once while it is fetched again. In memory only, one per page, and
// kept with who it was loaded for: what a list holds depends on the account.
const lists = new Map<string, { owner: string; rows: SystemRow[] }>()

/** The list last kept for `page`, or null when there is none for this `owner`. */
export function keptSystems(page: string, owner: string): SystemRow[] | null {
  const kept = lists.get(page)
  return kept?.owner === owner ? kept.rows : null
}

export function keepSystems(page: string, owner: string, rows: SystemRow[]): void {
  lists.set(page, { owner, rows })
}

/** Drop every kept list: on sign-out, and when files change under the library. */
export function forgetSystems(): void {
  lists.clear()
}
