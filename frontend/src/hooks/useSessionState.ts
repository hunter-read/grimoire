import { useState, useEffect, useCallback, useRef, type Dispatch, type SetStateAction } from 'react'

/**
 * Like useState, but the value is persisted in sessionStorage so it survives
 * in-session navigation (e.g. going to a detail view and coming back).
 * Values reset on a full page reload, which is the correct default.
 *
 * Supports plain values and Set objects.
 * Sets are stored as JSON arrays and rehydrated as Sets on load.
 *
 * Pass `restore: false` to start from `initial` and store it straight away,
 * replacing what an earlier visit left — used by views that persist state only
 * for a return trip (see useRestoredView). A fresh navigation starts clean, and
 * a later return reads back this visit's state. Storing only on change left an
 * untouched visit's predecessor in place, so returning from a book opened off
 * the shelf brought back a search the user had made on an earlier visit.
 *
 * When `key` changes the hook behaves as if it had just mounted with the new
 * key: it reads that key's stored value (or `initial`), and never writes the
 * old key's value under the new one. A value set in the same update as the
 * key change is still stored, under the old key it was set for. Don't call the
 * setter at transition priority (inside startTransition) across a key change:
 * React may replay that update after the key has moved on, onto the new key.
 *
 * @param {string} key        sessionStorage key
 * @param {*}      initial    initial value (used only when no stored value exists)
 * @param {object} [opts]
 * @param {boolean} [opts.restore=true] whether to seed from the stored value
 * @returns [value, setValue] — same API as useState
 */
export interface SessionStateOptions {
  /** Whether to seed from the stored value (default true). */
  restore?: boolean
}

const store = (key: string, value: unknown): void => {
  try {
    sessionStorage.setItem(key, JSON.stringify(value instanceof Set ? [...value] : value))
  } catch {}
}

// The value together with the key it belongs to, so a write can only ever land
// under that key. `touched` says it was set since it was read: nothing is
// stored before then, so a mount never writes its own default back. `outgoing`
// is the previous key's last state, when the key changed after it was set (see
// the key change below).
interface KeyedValue<T> {
  key: string
  value: T
  touched: boolean
  outgoing?: KeyedValue<T>
}

export default function useSessionState<T>(
  key: string,
  initial: T,
  { restore = true }: SessionStateOptions = {}
): [T, Dispatch<SetStateAction<T>>] {
  const isSet = initial instanceof Set

  const read = (k: string): T => {
    if (!restore) return initial
    try {
      const raw = sessionStorage.getItem(k)
      if (raw === null) return initial
      const parsed: unknown = JSON.parse(raw)
      return isSet ? (new Set(parsed as Iterable<unknown>) as T) : (parsed as T)
    } catch {
      return initial
    }
  }

  const [state, setState] = useState<KeyedValue<T>>(() => ({
    key,
    value: read(key),
    touched: false,
  }))

  // A new key (e.g. moving between two systems on the same route, where React
  // keeps the component) starts from what that key has stored, as a fresh
  // mount with it would. Keeping the old value showed one system's state on
  // the other and then stored it under the other's key.
  // The old key's state goes along as `outgoing`: if it was set in the same
  // update as the key change it never committed, so it has not been stored, and
  // the write effect below stores it under its own key rather than dropping it.
  let current = state
  if (state.key !== key) {
    current = {
      key,
      value: read(key),
      touched: false,
      outgoing: state.touched ? state : undefined,
    }
    setState(current)
  }

  // Stable, like useState's own setter, so callbacks and memoised context
  // values built on it don't change identity on every render.
  // Setting the value it already holds changes nothing, as with useState.
  const setValue = useCallback((next: SetStateAction<T>) => {
    setState((prev) => {
      const value = typeof next === 'function' ? (next as (prevValue: T) => T)(prev.value) : next
      return Object.is(value, prev.value) ? prev : { key: prev.key, value, touched: true }
    })
  }, [])

  // Once per key: a fresh visit's starting value replaces the previous visit's
  // (see `restore` above).
  useEffect(() => {
    if (!restore) store(current.key, initial)
  }, [current.key]) // eslint-disable-line react-hooks/exhaustive-deps

  // The last state this effect stored. An outgoing state that is this one was
  // already written when it committed; writing it again would undo anything
  // stored under that key since.
  const lastStored = useRef<KeyedValue<T> | null>(null)
  useEffect(() => {
    const { outgoing } = current
    if (outgoing && outgoing !== lastStored.current) store(outgoing.key, outgoing.value)
    if (current.touched) {
      store(current.key, current.value)
      lastStored.current = current
    }
  }, [current])

  return [current.value, setValue]
}
