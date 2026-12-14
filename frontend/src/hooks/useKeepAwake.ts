import { useEffect, useState } from 'react'
import { getUserPrefs, saveUserPref } from './useUserPrefs'

// The per-browser preference, and the event that tells open views it changed.
const PREF = 'keepAwake'
const CHANGED = 'grimoire:keep-awake'

/**
 * Whether this browser can keep the screen on: it has the Screen Wake Lock API,
 * which it offers only to a secure page (HTTPS, or localhost). A plain-HTTP
 * address on the home network has none.
 */
export function wakeLockSupported(): boolean {
  return typeof navigator !== 'undefined' && 'wakeLock' in navigator && window.isSecureContext
}

/** The "keep the screen awake" preference: off unless chosen. */
export function getKeepAwake(): boolean {
  return getUserPrefs()[PREF] === true
}

/**
 * Set the preference, and tell the views already open. The choice travels
 * with the event, so it holds for this visit even where the browser refuses
 * to store it (storage blocked, or full).
 */
export function setKeepAwake(on: boolean): void {
  saveUserPref(PREF, on)
  window.dispatchEvent(new CustomEvent<boolean>(CHANGED, { detail: on }))
}

/** The preference, kept current when it changes in another view or tab. */
export function useKeepAwakePref(): [boolean, (on: boolean) => void] {
  const [enabled, setEnabled] = useState(getKeepAwake)
  useEffect(() => {
    const onChange = (e: Event) => setEnabled((e as CustomEvent<boolean>).detail)
    const onStorage = () => setEnabled(getKeepAwake())
    window.addEventListener(CHANGED, onChange)
    window.addEventListener('storage', onStorage)
    return () => {
      window.removeEventListener(CHANGED, onChange)
      window.removeEventListener('storage', onStorage)
    }
  }, [])
  return [enabled, setKeepAwake]
}

/**
 * Keep the screen from dimming or locking while `active` and the user has
 * chosen to (issue #1092): a book, a character sheet or campaign notes left
 * open at the table, untouched for a long while.
 *
 * The browser drops the lock whenever the tab is hidden, and may drop it on
 * its own while the page shows, so it is taken again each time the page comes
 * back into view or loses it, and released when the view closes. A refusal -
 * a phone in battery saver, say - is not an error: the screen just locks as it
 * always did, until the page next comes back into view.
 */
export default function useKeepAwake(active = true): void {
  const [enabled] = useKeepAwakePref()
  useEffect(() => {
    if (!active || !enabled || !wakeLockSupported()) return
    let lock: WakeLockSentinel | null = null
    let requesting = false
    // The page came back into view while a request was out: if that one
    // fails - it may have run while the page was hidden - ask once more.
    let askAgain = false
    let closed = false

    const acquire = async () => {
      if (closed || document.visibilityState !== 'visible') return
      if (lock && !lock.released) return
      if (requesting) {
        askAgain = true
        return
      }
      requesting = true
      askAgain = false
      try {
        const taken = await navigator.wakeLock.request('screen')
        if (closed) {
          void taken.release()
        } else {
          lock = taken
          // Dropped by the browser while still on screen: take it back.
          taken.addEventListener('release', onVisibility)
        }
      } catch {
        // Refused; the screen locks as usual.
      } finally {
        requesting = false
      }
      if (askAgain && !(lock && !lock.released)) void acquire()
    }
    const onVisibility = () => void acquire()

    void acquire()
    document.addEventListener('visibilitychange', onVisibility)
    return () => {
      closed = true
      document.removeEventListener('visibilitychange', onVisibility)
      lock?.removeEventListener('release', onVisibility)
      if (lock && !lock.released) void lock.release().catch(() => {})
      lock = null
    }
  }, [active, enabled])
}
