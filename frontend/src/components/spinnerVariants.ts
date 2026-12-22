/** The full-size drawings a Spinner can show, one per kind of page. */
export type SpinnerVariant =
  'book' | 'spell' | 'swords' | 'map' | 'token' | 'audio' | 'model' | 'd20' | 'd6'

/** Below this many pixels the drawings blur, so every variant is the small book. */
export const MIN_DETAILED_SIZE = 28

/** The size a page, or a pane filling one, loads at. */
export const PAGE_SPINNER_SIZE = 64

const SECTIONS: Record<string, SpinnerVariant> = {
  library: 'spell',
  armory: 'swords',
  maps: 'map',
  tokens: 'token',
  audio: 'audio',
  models: 'model',
  campaigns: 'd20',
  characters: 'd20',
  armies: 'd6',
  leagues: 'd6',
}

/**
 * The drawing for a route. A route's chunk and then its data load one after the
 * other, so both ask here (or name the same variant) rather than swapping
 * drawings half-way. The reader is a book wherever it was opened from.
 */
export function spinnerForPath(pathname: string): SpinnerVariant {
  if (pathname.startsWith('/library/book/')) return 'book'
  return SECTIONS[pathname.split('/')[1] ?? ''] ?? 'book'
}
