import { act, renderHook } from '@testing-library/react'
import useKeepAwake, {
  getKeepAwake,
  setKeepAwake,
  useKeepAwakePref,
  wakeLockSupported,
} from './useKeepAwake'

// A stand-in for the Screen Wake Lock API: each request hands back a sentinel
// that can be released, by the page or - as on a hidden tab - by the browser.
function installWakeLock() {
  const sentinels: { released: boolean; release: ReturnType<typeof vi.fn> }[] = []
  const request = vi.fn(async () => {
    const sentinel = {
      released: false,
      release: vi.fn(async () => {
        sentinel.released = true
      }),
    }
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

  it('does nothing where the browser cannot', async () => {
    setKeepAwake(true)
    renderHook(() => useKeepAwake())
    await settle()
    expect(getKeepAwake()).toBe(true)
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
        new Promise((resolve) => {
          const sentinel = { released: false, release: vi.fn(async () => {}) }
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
    expect(result.current[0]).toBe(false)
    act(() => result.current[1](true))
    expect(result.current[0]).toBe(true)
  })
})
