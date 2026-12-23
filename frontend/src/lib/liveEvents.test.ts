import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { CLIENT_ID } from '../api/clientId'
import { setAccessToken } from '../api/accessToken'
import {
  FakeStream,
  installLive,
  openStreams,
  sayHello,
  tell,
  uninstallLive,
} from '../test/fakeLive'
import {
  HELLO_MS,
  LINGER_MS,
  RETRY_MS,
  STEADY_MS,
  SILENCE_MS,
  isLive,
  isOwnChange,
  listenLive,
  liveStatus,
  restartLive,
  type LiveListener,
} from './liveEvents'
import { IDLE_AFTER_MS } from './userActivity'

const refresh = vi.hoisted(() => vi.fn())
vi.mock('../api/client', () => ({ refreshAccessToken: refresh }))

const jwt = (expiresIn: number) =>
  `h.${btoa(JSON.stringify({ sub: 'u', exp: Math.floor((Date.now() + expiresIn) / 1000) }))}.s`

let stops: (() => void)[] = []
const listen = (listener: LiveListener = {}) => {
  const stop = listenLive(listener)
  stops.push(stop)
  return stop
}
let hidden = false
const setHidden = (next: boolean) => {
  hidden = next
  document.dispatchEvent(new Event('visibilitychange'))
}
const wait = (ms: number) => vi.advanceTimersByTimeAsync(ms)
// The longest a wait can be stretched to spread reconnections out.
const waitForRetry = (attempt: number) => wait(RETRY_MS[attempt] * 1.5)

beforeEach(() => {
  vi.useFakeTimers()
  hidden = false
  vi.spyOn(document, 'hidden', 'get').mockImplementation(() => hidden)
  refresh.mockReset()
  installLive()
})
afterEach(async () => {
  stops.forEach((stop) => stop())
  stops = []
  await wait(LINGER_MS)
  uninstallLive()
  vi.useRealTimers()
  vi.restoreAllMocks()
})

describe('one connection', () => {
  it('is shared by everything on the page', () => {
    const a = vi.fn()
    const b = vi.fn()
    listen({ onEvent: a })
    listen({ onEvent: b })
    expect(FakeStream.opened).toHaveLength(1)
    expect(openStreams()[0].url).toBe('/api/events')
    sayHello({ type: 'note.updated', id: 'p1' })
    expect(a).toHaveBeenCalledExactlyOnceWith({ type: 'note.updated', id: 'p1' })
    expect(b).toHaveBeenCalledOnce()
  })

  it('outlives a change of page, and closes once nothing listens', async () => {
    const stop = listen()
    sayHello()
    stop()
    await wait(LINGER_MS / 2)
    const next = listen()
    await wait(LINGER_MS * 2)
    expect(openStreams()).toHaveLength(1)
    next()
    await wait(LINGER_MS)
    expect(openStreams()).toHaveLength(0)
    expect(isLive()).toBe(false)
  })

  it('is given up by a tab nobody can see, and made again when it is back', async () => {
    const onEvent = vi.fn()
    listen({ onEvent })
    sayHello()
    setHidden(true)
    await wait(LINGER_MS)
    expect(openStreams()).toHaveLength(0)
    await wait(SILENCE_MS * 2)
    expect(FakeStream.opened).toHaveLength(1)

    setHidden(false)
    expect(openStreams()).toHaveLength(1)
    sayHello()
    expect(onEvent).toHaveBeenCalledExactlyOnceWith({ type: 'resync' })
  })

  it('stays through a short look away', async () => {
    listen()
    sayHello()
    setHidden(true)
    await wait(LINGER_MS / 2)
    setHidden(false)
    await wait(LINGER_MS)
    expect(FakeStream.opened).toHaveLength(1)
    expect(isLive()).toBe(true)
  })

  it('is not opened with nobody signed in, or where the browser has none', () => {
    setAccessToken(null)
    listen()
    expect(FakeStream.opened).toHaveLength(0)
    setAccessToken('token')
    Reflect.deleteProperty(globalThis, 'EventSource')
    listen()
    expect(FakeStream.opened).toHaveLength(0)
  })

  it('starts over for another account', () => {
    listen()
    sayHello({ type: 'scan.status', status: { running: true } })
    restartLive()
    expect(isLive()).toBe(false)
    expect(liveStatus('scan.status')).toBeUndefined()
    expect(FakeStream.opened).toHaveLength(2)
    expect(openStreams()).toHaveLength(1)
  })
})

describe('whether it is live', () => {
  it('is only once the server has said hello', () => {
    const onLive = vi.fn()
    listen({ onLive })
    expect(isLive()).toBe(false)
    sayHello()
    expect(isLive()).toBe(true)
    expect(onLive).toHaveBeenCalledExactlyOnceWith(true)
  })

  it('never is behind a proxy that holds the stream back, which is retried ever less', async () => {
    const onLive = vi.fn()
    listen({ onLive })
    await wait(HELLO_MS)
    expect(openStreams()).toHaveLength(0)
    for (let attempt = 0; attempt < RETRY_MS.length; attempt++) {
      await waitForRetry(attempt)
      expect(FakeStream.opened).toHaveLength(attempt + 2)
      await wait(HELLO_MS)
    }
    expect(onLive).not.toHaveBeenCalled()
  })

  it('ends with an error, and comes back', async () => {
    const onLive = vi.fn()
    const onEvent = vi.fn()
    listen({ onLive, onEvent })
    sayHello()
    openStreams()[0].onerror!()
    expect(isLive()).toBe(false)
    expect(openStreams()).toHaveLength(0)
    await waitForRetry(0)
    sayHello()
    expect(onLive.mock.calls).toEqual([[true], [false], [true]])
    expect(onEvent).toHaveBeenCalledExactlyOnceWith({ type: 'resync' })
  })

  it('ends when the line goes quiet, which pings prevent', async () => {
    listen()
    sayHello()
    await wait(SILENCE_MS - 1)
    tell({ type: 'ping' })
    await wait(SILENCE_MS - 1)
    expect(isLive()).toBe(true)
    await wait(1)
    expect(isLive()).toBe(false)
  })

  it('is tried ever less when each stream is cut soon after its hello', async () => {
    listen()
    for (let attempt = 0; attempt < 3; attempt++) {
      sayHello()
      openStreams()[0].onerror!()
      await wait(RETRY_MS[attempt] - 1)
      expect(openStreams()).toHaveLength(0)
      await waitForRetry(attempt)
      expect(openStreams()).toHaveLength(1)
    }
    sayHello()
    await wait(STEADY_MS)
    openStreams()[0].onerror!()
    await waitForRetry(0)
    expect(openStreams()).toHaveLength(1)
  })

  it('forgets old failures once it lasted, though it was closed for want of a listener', async () => {
    const stop = listen()
    for (let attempt = 0; attempt < 4; attempt++) {
      openStreams()[0].onerror!()
      await waitForRetry(attempt)
    }
    sayHello()
    await wait(STEADY_MS)
    stop()
    await wait(LINGER_MS)
    listen()
    openStreams()[0].onerror!()
    await waitForRetry(0)
    expect(openStreams()).toHaveLength(1)
  })

  it('is tried again at once when the network is back', async () => {
    listen()
    for (let attempt = 0; attempt < 4; attempt++) {
      openStreams()[0].onerror!()
      await waitForRetry(attempt)
    }
    openStreams()[0].onerror!()
    const before = FakeStream.opened.length
    window.dispatchEvent(new Event('online'))
    expect(FakeStream.opened).toHaveLength(before + 1)
    window.dispatchEvent(new Event('online'))
    expect(FakeStream.opened).toHaveLength(before + 1)
  })
})

describe('what it tells', () => {
  it('asks a page that waited long for the hello to load again', async () => {
    const early = vi.fn()
    const late = vi.fn()
    listen({ onEvent: early })
    await wait(5_000)
    listen({ onEvent: late })
    sayHello()
    expect(early).toHaveBeenCalledExactlyOnceWith({ type: 'resync' })
    expect(late).not.toHaveBeenCalled()
  })

  it('keeps a job’s last status, for as long as it is live', () => {
    listen()
    sayHello({ type: 'scan.status', status: { running: true } })
    expect(liveStatus('scan.status')).toEqual({ running: true })
    expect(liveStatus('duplicates.status')).toBeUndefined()
    openStreams()[0].onerror!()
    expect(liveStatus('scan.status')).toBeUndefined()
  })

  it('skips a message it cannot read', () => {
    const onEvent = vi.fn()
    listen({ onEvent })
    sayHello()
    openStreams()[0].say('not json')
    expect(onEvent).not.toHaveBeenCalled()
    expect(isLive()).toBe(true)
  })

  it('knows this tab’s own changes', () => {
    expect(isOwnChange({ type: 'note.updated', origin: CLIENT_ID })).toBe(true)
    expect(isOwnChange({ type: 'note.updated', origin: 'another-tab' })).toBe(false)
    expect(isOwnChange({ type: 'note.updated' })).toBe(false)
  })
})

describe('an access token that has run out', () => {
  it('is renewed before connecting', async () => {
    refresh.mockImplementation(async () => {
      setAccessToken(jwt(60_000))
      return 'new'
    })
    setAccessToken(jwt(1_000))
    listen()
    listen()
    expect(FakeStream.opened).toHaveLength(0)
    await wait(0)
    expect(refresh).toHaveBeenCalledOnce()
    expect(FakeStream.opened).toHaveLength(1)
  })

  it('is tried again later when that fails', async () => {
    refresh.mockResolvedValue(null)
    setAccessToken(jwt(1_000))
    listen()
    await wait(0)
    await waitForRetry(0)
    expect(refresh).toHaveBeenCalledTimes(2)
    expect(FakeStream.opened).toHaveLength(0)
  })

  it('opens nothing for somebody who signed out while it was renewed', async () => {
    refresh.mockResolvedValue('new')
    setAccessToken(jwt(1_000))
    listen()
    setAccessToken(null)
    restartLive()
    await wait(0)
    expect(refresh).toHaveBeenCalledOnce()
    expect(FakeStream.opened).toHaveLength(0)
  })

  it('waits for somebody to be back at the tab', async () => {
    // Renewing the session is use of it, which an unattended tab must not claim.
    refresh.mockResolvedValue('new')
    listen()
    sayHello()
    setAccessToken(jwt(1_000))
    vi.setSystemTime(Date.now() + IDLE_AFTER_MS)
    openStreams()[0].onerror!()
    await waitForRetry(0)
    expect(refresh).not.toHaveBeenCalled()

    window.dispatchEvent(new Event('pointermove'))
    await wait(0)
    expect(refresh).toHaveBeenCalledOnce()
    expect(openStreams()).toHaveLength(1)
  })
})
