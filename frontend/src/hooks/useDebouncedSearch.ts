import { useCallback, useEffect, useMemo, useRef, useState } from 'react'

// How long typing has to pause before the search is applied.
export const SEARCH_DELAY = 200

interface Searchable {
  filters: { search?: string }
}

type Update<S> = S | ((state: S) => S)

export interface DebouncedSearch<S> {
  /** The state as the reader sees it: what is applied, plus any text still being typed. */
  state: S
  /** Change anything else. Applied at once, along with text still being typed. */
  setState: (next: Update<S>) => void
  /** The text to show in the box. */
  search: string
  /** Type into the box: applied after a pause, or at once when it is emptied. */
  setSearch: (text: string) => void
  /** Apply what has been typed now (Enter). */
  applySearch: () => void
}

function withSearch<S extends Searchable>(state: S, text: string): S {
  return { ...state, filters: { ...state.filters, search: text || undefined } }
}

/**
 * The search text of a sort/filter state, applied when typing pauses rather
 * than on every letter, each of which would be a round of requests.
 *
 * Typed text belongs to the state it was typed over. If that state is replaced
 * by anything but this hook - Back, a link, the saved default arriving - the box
 * follows the new one, and the old text is never applied on top of it. The state
 * handed out already includes the typed text, so a control that builds its next
 * state from it (a sort change) carries the text along, and one that brings its
 * own (a saved filter) replaces it.
 *
 * A change is queued before it is drawn, so a letter or the timer can land in
 * between. That is why the states made here are remembered: text typed over one
 * of them is kept, and text is checked against the state it is applied to.
 */
export default function useDebouncedSearch<S extends Searchable>(
  applied: S,
  apply: (next: Update<S>) => void
): DebouncedSearch<S> {
  const [typed, setTyped] = useState<{ text: string; over: S } | null>(null)
  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined)

  const own = useRef(new WeakSet<S>())
  const pending = typed && (typed.over === applied || own.current.has(applied)) ? typed : null
  const latest = useRef({ applied, pending, apply })
  latest.current = { applied, pending, apply }

  const settle = useCallback((next: Update<S>) => {
    clearTimeout(timer.current)
    latest.current.pending = null
    setTyped(null)
    if (typeof next !== 'function') {
      latest.current.apply(next)
      return
    }
    latest.current.apply((state) => {
      const made = (next as (state: S) => S)(state)
      if (made !== state) own.current.add(made)
      return made
    })
  }, [])

  // The state with the typed text in it, unless something else replaced it.
  const carry = useCallback((state: S, { text, over }: { text: string; over: S }) => {
    return state === over || own.current.has(state) ? withSearch(state, text) : state
  }, [])

  const applySearch = useCallback(() => {
    const typing = latest.current.pending
    if (typing) settle((state) => carry(state, typing))
  }, [settle, carry])

  const setSearch = useCallback(
    (text: string) => {
      if (!text) {
        settle((state) => withSearch(state, ''))
        return
      }
      const next = { text, over: latest.current.applied }
      latest.current.pending = next
      setTyped(next)
      clearTimeout(timer.current)
      timer.current = setTimeout(applySearch, SEARCH_DELAY)
    },
    [settle, applySearch]
  )

  const setState = useCallback(
    (next: Update<S>) => {
      const typing = latest.current.pending
      settle(
        typeof next === 'function' && typing
          ? (state) => (next as (state: S) => S)(carry(state, typing))
          : next
      )
    },
    [settle, carry]
  )

  useEffect(() => () => clearTimeout(timer.current), [])

  const state = useMemo(
    () => (pending ? withSearch(applied, pending.text) : applied),
    [applied, pending]
  )
  return { state, setState, search: state.filters.search || '', setSearch, applySearch }
}
