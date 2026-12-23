import { useEffect, useRef, useState } from 'react'
import { isLive, listenLive, type LiveEvent } from '../lib/liveEvents'
import { isUserActive, onUserReturn } from '../lib/userActivity'

/** Changes arriving together are answered with one refresh, this long after the first. */
export const GATHER_MS = 250

interface Options {
  /** Hold refreshes back while nobody is using the tab, and catch up after. */
  whileActive?: boolean
  /**
   * Whether to refresh when events may have been missed. Always, unless this
   * says otherwise: a refresh that costs a lot can leave out a short gap.
   */
  afterGap?: () => boolean
}

/**
 * Run `refresh` when something `matches` says this page shows has changed, or
 * when events may have been missed (the stream was down, or the tab hidden).
 *
 * Refreshes never overlap: a change during one runs it once more afterwards, so
 * an older answer can't land on top of a newer one. `refresh` should resolve
 * when it is done, and handle its own failures. Both functions are held in
 * refs, so inline arrows are fine.
 */
export default function useLiveUpdates(
  matches: (event: LiveEvent) => boolean,
  refresh: () => Promise<unknown> | void,
  { whileActive = false, afterGap }: Options = {}
): void {
  const latest = useRef({ matches, refresh, afterGap })
  latest.current = { matches, refresh, afterGap }

  useEffect(() => {
    let timer: ReturnType<typeof setTimeout> | undefined
    let running = false
    let again = false
    let stopped = false
    let missed = false

    const run = async () => {
      timer = undefined
      running = true
      try {
        await latest.current.refresh()
      } catch {
        // The page keeps what it has, and the next change tries again.
      }
      running = false
      if (again && !stopped) ask()
    }
    const ask = () => {
      if (whileActive && !isUserActive()) {
        missed = true
        return
      }
      if (running) again = true
      else if (!timer) {
        again = false
        timer = setTimeout(() => void run(), GATHER_MS)
      }
    }
    const stopListening = listenLive({
      onEvent: (event) => {
        const { matches: wanted, afterGap: worthIt } = latest.current
        if (event.type === 'resync' ? (worthIt?.() ?? true) : wanted(event)) ask()
      },
    })
    const stopWatching = whileActive
      ? onUserReturn(() => {
          if (!missed) return
          missed = false
          ask()
        })
      : undefined
    return () => {
      stopped = true
      clearTimeout(timer)
      stopListening()
      stopWatching?.()
    }
  }, [whileActive])
}

/** Whether live updates are arriving. While they are, nothing needs to poll. */
export function useIsLive(): boolean {
  const [live, setLive] = useState(isLive)
  useEffect(() => {
    setLive(isLive())
    return listenLive({ onLive: setLive })
  }, [])
  return live
}
