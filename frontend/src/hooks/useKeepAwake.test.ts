import { act, renderHook } from '@testing-library/react'
import useKeepAwake, {
  getKeepAwake,
  setKeepAwake,
  useKeepAwakePref,
  wakeLockSupported,
} from './useKeepAwake'

interface FakeSentinel extends EventTarget {
  released: boolean
  release: ReturnType<typeof vi.fn>
}

// A sentinel that can be released by the page, or - as on a hidden tab, or a
// phone saving power - by the browser, which then fires `release`.
function makeSentinel(): FakeSentinel {
  const sentinel = Object.assign(new EventTarget(), {
    released: false,
    release: vi.fn(async () => {
      sentinel.released = true
    }),
  })
  return sentinel
}

function dropByBrowser(sentinel: FakeSentinel) {
  sentinel.released = true
  sentinel.dispatchEvent(new Event('release'))
}

// A stand-in for the Screen Wake Lock API.
function installWakeLock() {
  const sentinels: FakeSentinel[] = []
  const request = vi.fn(async (): Promise<FakeSentinel> => {
    const sentinel = makeSentinel()
    sentinels.push(sentinel)
    return sentinel
  })
  Object.defineProperty(navigator, 'wakeLock', { value: { request }, configurable: true })
  vi.stubGlobal('isSecureContext', true)
  return { request, sentinels }
}

function setVisibility(state: 'visible' | 'hidden') {
  Object.defineProperty(document, 'visibilityState', { value: state, configurable: true })
  document.dispatchEvent(new Event('visibilitychange'))
}

// Lets the hook's pending request settle.
const settle = () => act(async () => {})

describe('useKeepAwake', () => {
  beforeEach(() => {
    localStorage.clear()
    setVisibility('visible')
  })
  afterEach(() => {
    // Delete rather than redefine: an own `wakeLock` of any value would still
    // read as supported.
    delete (navigator as unknown as Record<string, unknown>).wakeLock
    vi.unstubAllGlobals()
  })

  it('needs the API and a secure page', () => {
    expect(wakeLockSupported()).toBe(false)
    installWakeLock()
    expect(wakeLockSupported()).toBe(true)
    vi.stubGlobal('isSecureContext', false)
    expect(wakeLockSupported()).toBe(false)
  })

  it('is off until chosen', () => {
    expect(getKeepAwake()).toBe(false)
    setKeepAwake(true)
    expect(getKeepAwake()).toBe(true)
  })

  it('takes no lock while the preference is off', async () => {
    const { request } = installWakeLock()
    renderHook(() => useKeepAwake())
    await settle()
    expect(request).not.toHaveBeenCalled()
  })

  it('takes no lock for a view that is not active', async () => {
    const { request } = installWakeLock()
    setKeepAwake(true)
    renderHook(() => useKeepAwake(false))
    await settle()
    expect(request).not.toHaveBeenCalled()
  })

  it('asks nothing of a browser that cannot', async () => {
    const { request } = installWakeLock()
    vi.stubGlobal('isSecureContext', false)
    setKeepAwake(true)
    renderHook(() => useKeepAwake())
    await settle()
    expect(request).not.toHaveBeenCalled()
  })

  it('takes the lock back when the browser drops it on screen', async () => {
    const { request, sentinels } = installWakeLock()
    setKeepAwake(true)
    renderHook(() => useKeepAwake())
    await settle()
    dropByBrowser(sentinels[0])
    await settle()
    expect(request).toHaveBeenCalledTimes(2)
  })

  it('asks again when the page returned while a refused request was out', async () => {
    const { request } = installWakeLock()
    let refuse!: () => void
    request.mockImplementationOnce(
      () => new Promise<FakeSentinel>((_, reject) => (refuse = () => reject(new Error('hidden'))))
    )
    setKeepAwake(true)
    renderHook(() => useKeepAwake())
    setVisibility('hidden')
    setVisibility('visible')
    refuse()
    await settle()
    expect(request).toHaveBeenCalledTimes(2)
  })

  it('holds the lock while open and releases it on leaving', async () => {
    const { request, sentinels } = installWakeLock()
    setKeepAwake(true)
    const { unmount } = renderHook(() => useKeepAwake())
    await settle()
    expect(request).toHaveBeenCalledWith('screen')
    unmount()
    expect(sentinels[0].release).toHaveBeenCalled()
  })

  it('takes the lock again when the page comes back into view', async () => {
    const { request, sentinels } = installWakeLock()
    setKeepAwake(true)
    renderHook(() => useKeepAwake())
    await settle()
    // Hiding the tab: the browser drops the lock, and none is asked for.
    sentinels[0].released = true
    setVisibility('hidden')
    await settle()
    expect(request).toHaveBeenCalledTimes(1)
    setVisibility('visible')
    await settle()
    expect(request).toHaveBeenCalledTimes(2)
    // Still held: no second lock on another visibility change.
    setVisibility('visible')
    await settle()
    expect(request).toHaveBeenCalledTimes(2)
  })

  it('follows the preference while open', async () => {
    const { request, sentinels } = installWakeLock()
    renderHook(() => useKeepAwake())
    await settle()
    act(() => setKeepAwake(true))
    await settle()
    expect(request).toHaveBeenCalledTimes(1)
    act(() => setKeepAwake(false))
    await settle()
    expect(sentinels[0].release).toHaveBeenCalled()
  })

  it('lets the screen lock as usual when the browser refuses', async () => {
    const { request } = installWakeLock()
    request.mockRejectedValueOnce(new Error('battery saver'))
    setKeepAwake(true)
    renderHook(() => useKeepAwake())
    await settle()
    expect(request).toHaveBeenCalledTimes(1)
  })

  it('gives back a lock granted after the view closed', async () => {
    const { request, sentinels } = installWakeLock()
    let grant!: () => void
    request.mockImplementationOnce(
      () =>
        new Promise<FakeSentinel>((resolve) => {
          const sentinel = makeSentinel()
          sentinels.push(sentinel)
          grant = () => resolve(sentinel)
        })
    )
    setKeepAwake(true)
    const { unmount } = renderHook(() => useKeepAwake())
    unmount()
    grant()
    await settle()
    expect(sentinels[0].release).toHaveBeenCalled()
  })

  it('shares the preference between views', () => {
    const { result } = renderHook(() => useKeepAwakePref())
    const other = renderHook(() => useKeepAwakePref())
    expect(result.current[0]).toBe(false)
    act(() => result.current[1](true))
    expect(result.current[0]).toBe(true)
    expect(other.result.current[0]).toBe(true)
  })

  it('holds the choice where it cannot be stored', () => {
    vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {
      throw new Error('quota')
    })
    const { result } = renderHook(() => useKeepAwakePref())
    act(() => result.current[1](true))
    expect(result.current[0]).toBe(true)
    vi.restoreAllMocks()
  })

  it('follows a change made in another tab', () => {
    const { result } = renderHook(() => useKeepAwakePref())
    localStorage.setItem('grimoire:user-prefs', JSON.stringify({ keepAwake: true }))
    act(() => {
      window.dispatchEvent(new Event('storage'))
    })
    expect(result.current[0]).toBe(true)
  })
})
