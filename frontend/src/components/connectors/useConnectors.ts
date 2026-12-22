import { useCallback, useEffect, useState } from 'react'
import { connectors as connectorsApi, type ConnectorInfo } from '../../api/connectors'
import { useAuth } from '../../context/AuthContext'

// The installed connectors and the caller's connection to each. The same for
// every page, so one request serves the session; saving or removing a key, or
// an admin changing an address, clears it. It holds one person's connections,
// so it belongs to whoever is signed in: someone else signing in on the same
// tab starts again rather than seeing the last person's.
let pending: Promise<ConnectorInfo[]> | null = null
let settled: ConnectorInfo[] | null = null
let owner: string | null = null
const listeners = new Set<(list: ConnectorInfo[]) => void>()

/** Forget the cached list, and tell every mounted hook the new one. */
export function setConnectors(list: ConnectorInfo[] | null): void {
  settled = list
  pending = null
  if (list) listeners.forEach((listen) => listen(list))
}

/**
 * Fetch the list again and hand it to every mounted hook: for a change made
 * elsewhere, such as an add-on installed or removed, that adds or takes away a
 * connector the open pages should show at once.
 */
export function refreshConnectors(): void {
  setConnectors(null)
  // A failure leaves the old list on screen; the next page to mount retries.
  load().catch(() => undefined)
}

function load(): Promise<ConnectorInfo[]> {
  if (!pending) {
    // Whose list this is: an answer that arrives after someone else signed
    // in is theirs alone, and is neither kept nor handed to anyone.
    const startedFor = owner
    pending = connectorsApi
      .list()
      .then((res) => {
        if (owner !== startedFor) return []
        settled = res.connectors
        listeners.forEach((listen) => listen(res.connectors))
        return res.connectors
      })
      .catch((e: unknown) => {
        // A blip must not hide every "Send to" for the rest of the session.
        pending = null
        throw e
      })
  }
  return pending
}

export interface UseConnectors {
  /** null while loading, and [] when the request fails or none are installed. */
  connectors: ConnectorInfo[] | null
  reload: () => Promise<void>
}

/** The installed connectors, cached for the session. `enabled` false skips the request. */
export default function useConnectors(enabled = true): UseConnectors {
  const userId = useAuth()?.user?.id ?? ''
  if (owner !== userId) {
    owner = userId
    settled = null
    pending = null
  }
  const [list, setList] = useState<ConnectorInfo[] | null>(settled)
  useEffect(() => {
    if (!enabled) return undefined
    let active = true
    const listen = (next: ConnectorInfo[]) => active && setList(next)
    listeners.add(listen)
    if (!settled) {
      load()
        .then((next) => active && setList(next))
        .catch(() => active && setList([]))
    }
    return () => {
      active = false
      listeners.delete(listen)
    }
  }, [enabled, userId])
  const reload = useCallback(async () => {
    setConnectors(null)
    try {
      setList(await load())
    } catch {
      setList([])
    }
  }, [])
  return { connectors: list, reload }
}
