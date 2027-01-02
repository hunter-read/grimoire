import { accessTokenExpiry, getAccessToken } from '../api/accessToken'
import { refreshAccessToken, type Schema } from '../api/client'
import { CLIENT_ID } from '../api/clientId'
import { isUserActive, onUserReturn } from './userActivity'

/**
 * Live updates (issue #1155): this tab's one connection to `/api/events`.
 *
 * A browser allows about six connections to a site over HTTP/1.1, across all of
 * its tabs, and a stream holds one for as long as it is open. So everything on
 * a page shares this one, and a tab nobody can see gives its own up: whatever
 * it missed is asked for again when it is back on screen.
 *
 * Nothing here is needed for a page to work. Until the server has said hello -
 * a proxy may hold the stream back, or refuse it - `isLive()` stays false and
 * the pages that poll carry on polling.
 */

export type LiveEvent = Schema<'LiveEvent'>
export type JobStatusType = 'scan.status' | 'duplicates.status'

export interface LiveListener {
  /** Every event but the connection's own. `resync`: some may have been missed. */
  onEvent?: (event: LiveEvent) => void
  /** The stream started or stopped delivering. */
  onLive?: (live: boolean) => void
}

/** The server says something every 20 seconds; this long without is a dead line. */
export const SILENCE_MS = 45_000
/** How long a stream may take to say hello before it counts as held back. */
export const HELLO_MS = 10_000
/** How long the stream outlives its last listener, or the tab's last glance. */
export const LINGER_MS = 10_000
/** Waits between attempts, the last of them repeated. */
export const RETRY_MS = [1_000, 2_000, 5_000, 15_000, 60_000, 300_000]
/**
 * A stream that lasted this long worked. One cut sooner counts as a failed
 * attempt even after its hello, or a proxy that ends each after a moment would
 * have every page connect, and load again, once a second.
 */
export const STEADY_MS = 30_000
// Events between a page's own first request and the hello are missed. Within
// this long of each other that is a moment; past it the page asks again.
const FRESH_MS = 2_000
// A token this close to its end would be refused by the time it arrives.
const EXPIRY_MARGIN_MS = 10_000

// Each listener, with when it began to hear everything - or rather when what it
// shows was last known to be current. Zero once the stream has dropped.
const listeners = new Map<LiveListener, number>()
const statuses = new Map<JobStatusType, NonNullable<LiveEvent['status']>>()

let source: EventSource | null = null
let live = false
let attempts = 0
let liveSince = 0
// Bumped to abandon an attempt still waiting on a token.
let attempt = 0
let connecting = false
let stopWatchingUser: (() => void) | undefined
let retryTimer: ReturnType<typeof setTimeout> | undefined
let silenceTimer: ReturnType<typeof setTimeout> | undefined
let lingerTimer: ReturnType<typeof setTimeout> | undefined

/** Whether events are arriving, so nothing needs to poll for what they tell. */
export function isLive(): boolean {
  return live
}

/** The job's status as the stream last told it; undefined while it isn't telling. */
export function liveStatus(type: JobStatusType): LiveEvent['status'] | undefined {
  return live ? statuses.get(type) : undefined
}

/** Whether this tab made the change an event is about. */
export function isOwnChange(event: LiveEvent): boolean {
  return event.origin === CLIENT_ID
}

function setLive(next: boolean): void {
  if (live === next) return
  live = next
  if (!next) statuses.clear()
  for (const listener of [...listeners.keys()]) listener.onLive?.(next)
}

function tell(event: LiveEvent): void {
  for (const listener of [...listeners.keys()]) listener.onEvent?.(event)
}

// Close the stream, if there is one, and stop trying for another.
function disconnect(): void {
  if (live && Date.now() - liveSince >= STEADY_MS) attempts = 0
  attempt += 1
  connecting = false
  clearTimeout(retryTimer)
  clearTimeout(silenceTimer)
  retryTimer = undefined
  source?.close()
  source = null
  for (const listener of listeners.keys()) listeners.set(listener, 0)
  setLive(false)
}

const wanted = (): boolean => listeners.size > 0 && !document.hidden

function retry(): void {
  disconnect()
  if (!wanted()) return
  const wait = RETRY_MS[Math.min(attempts, RETRY_MS.length - 1)]
  attempts += 1
  // Spread out, so a restarted server isn't met by every tab at once.
  retryTimer = setTimeout(() => void connect(), wait * (1 + Math.random() / 2))
}

function expectWithin(ms: number): void {
  clearTimeout(silenceTimer)
  silenceTimer = setTimeout(retry, ms)
}

function onHello(): void {
  setLive(true)
  const now = Date.now()
  liveSince = now
  for (const [listener, since] of [...listeners]) {
    listeners.set(listener, now)
    if (now - since > FRESH_MS) listener.onEvent?.({ type: 'resync' })
  }
}

function onMessage(message: MessageEvent<string>): void {
  expectWithin(SILENCE_MS)
  let event: LiveEvent
  try {
    event = JSON.parse(message.data) as LiveEvent
  } catch {
    return
  }
  if (event.type === 'hello') return onHello()
  if (event.type === 'ping') return
  if ((event.type === 'scan.status' || event.type === 'duplicates.status') && event.status) {
    statuses.set(event.type, event.status)
  }
  tell(event)
}

async function connect(): Promise<void> {
  if (source || connecting || !wanted() || typeof EventSource === 'undefined') return
  // Nobody is signed in. A page that needs live updates mounts after a sign-in.
  if (!getAccessToken()) return
  const expiry = accessTokenExpiry()
  if (expiry !== null && expiry - EXPIRY_MARGIN_MS < Date.now()) {
    // The stream signs in with a cookie of the same age. Getting a new one
    // counts as using the session, which a tab left on its own must not do:
    // `onUserReturn` tries again when somebody is back.
    if (!isUserActive()) return
    const mine = ++attempt
    connecting = true
    const token = await refreshAccessToken()
    if (mine !== attempt) return
    connecting = false
    if (!token) return retry()
  }
  clearTimeout(retryTimer)
  retryTimer = undefined
  const opened = new EventSource('/api/events')
  source = opened
  expectWithin(HELLO_MS)
  opened.onmessage = (message: MessageEvent<string>) => {
    if (source === opened) onMessage(message)
  }
  // Left to itself the browser would retry with whatever cookie it has, for
  // ever, and give up for good on a refusal. `retry` does neither.
  opened.onerror = () => {
    if (source === opened) retry()
  }
}

// Try now rather than when the wait is over: the network or the user is back.
function connectNow(): void {
  if (source || !wanted()) return
  attempts = 0
  void connect()
}

// Give the stream up, if by then there is still nobody to have it open for.
function lingerThenClose(): void {
  clearTimeout(lingerTimer)
  lingerTimer = setTimeout(() => {
    if (wanted()) return
    disconnect()
    if (listeners.size === 0) stopWatchingUser?.()
  }, LINGER_MS)
}

function onVisibilityChange(): void {
  if (document.hidden) lingerThenClose()
  else connectNow()
}

function attach(): void {
  if (stopWatchingUser) return
  document.addEventListener('visibilitychange', onVisibilityChange)
  window.addEventListener('online', connectNow)
  const stop = onUserReturn(connectNow)
  stopWatchingUser = () => {
    document.removeEventListener('visibilitychange', onVisibilityChange)
    window.removeEventListener('online', connectNow)
    stop()
    stopWatchingUser = undefined
  }
}

/**
 * Listen for live updates, which opens the stream if it isn't. Returns the
 * function that stops. The stream stays open a little after the last listener
 * has gone, so going from one page to the next keeps it.
 */
export function listenLive(listener: LiveListener): () => void {
  listeners.set(listener, Date.now())
  attach()
  void connect()
  return () => {
    listeners.delete(listener)
    if (listeners.size === 0) lingerThenClose()
  }
}

/** Somebody else is signed in now: drop the stream, and open their own. */
export function restartLive(): void {
  attempts = 0
  disconnect()
  void connect()
}
