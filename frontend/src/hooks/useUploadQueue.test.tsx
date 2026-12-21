import { StrictMode } from 'react'
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { setAccessToken } from '../api/accessToken'
import { renderHook, act, waitFor } from '@testing-library/react'
import useUploadQueue from './useUploadQueue'

// A controllable XMLHttpRequest stand-in: jsdom has no real one that uploads,
// and the queue's whole contract is what it does with load/error/abort.
const sockets: FakeXHR[] = []

class FakeXHR {
  // `declare` so the fields are typed without being emitted: the constructor
  // and the hook under test assign them, exactly as before.
  declare upload: {
    onprogress?: (e: { lengthComputable: boolean; loaded: number; total: number }) => void
  }
  declare status: number
  declare responseText: string
  declare headers: Record<string, string>
  declare responseHeaders: Record<string, string>
  declare method: string
  declare url: string
  declare body: unknown
  declare onabort: (() => void) | undefined
  declare onload: () => void
  declare onerror: () => void
  constructor() {
    this.upload = {}
    this.status = 0
    this.responseText = ''
    this.headers = {}
    this.responseHeaders = {}
    sockets.push(this)
  }
  getResponseHeader(name: string): string | null {
    return this.responseHeaders[name] ?? null
  }
  open(method: string, url: string) {
    this.method = method
    this.url = url
  }
  setRequestHeader(k: string, v: string) {
    this.headers[k] = v
  }
  send(body: unknown) {
    this.body = body
  }
  abort() {
    this.onabort?.()
  }
  // Test helpers.
  succeed(name = 'x.pdf') {
    this.status = 200
    this.responseText = JSON.stringify({ name, path: `books/${name}`, size: 1 })
    this.onload()
  }
  fail(status = 400, detail = 'Unsupported file type', headers: Record<string, string> = {}) {
    this.status = status
    this.responseText = JSON.stringify({ detail })
    this.responseHeaders = headers
    this.onload()
  }
  // The server's answer to an expired token, marked so a client can tell it
  // from any other 401.
  expire() {
    this.fail(401, 'Token expired - please log in again', { 'X-Token-Expired': '1' })
  }
  networkError() {
    this.onerror()
  }
  progress(loaded: number, total: number) {
    this.upload.onprogress?.({ lengthComputable: true, loaded, total })
  }
}

const mkFile = (name: string, size = 10) => {
  const f = new File(['x'.repeat(size)], name, { type: 'application/pdf' })
  return f
}

beforeEach(() => {
  sockets.length = 0
  vi.stubGlobal('XMLHttpRequest', FakeXHR)
  setAccessToken('tok')
})

afterEach(() => {
  vi.unstubAllGlobals()
  localStorage.clear()
  setAccessToken(null)
})

describe('useUploadQueue', () => {
  it('starts queued uploads and reports them as done', async () => {
    const { result } = renderHook(() => useUploadQueue())

    act(() => {
      result.current.enqueue([{ file: mkFile('a.pdf') }], 'books/System')
    })
    await waitFor(() => expect(sockets).toHaveLength(1))
    expect(result.current.items[0].status).toBe('uploading')

    act(() => sockets[0].succeed('a.pdf'))
    await waitFor(() => expect(result.current.items[0].status).toBe('done'))
    expect(result.current.counts.done).toBe(1)
  })

  it('sends the destination and relative directory with each file', async () => {
    const { result } = renderHook(() => useUploadQueue())
    act(() => {
      result.current.enqueue([{ file: mkFile('phb.pdf'), relativeDir: 'Core/2024' }], 'books/DnD')
    })
    await waitFor(() => expect(sockets).toHaveLength(1))

    const body = sockets[0].body as FormData
    expect(body.get('destination')).toBe('books/DnD')
    // A dropped folder keeps its shape via this path.
    expect(body.get('relative_dir')).toBe('Core/2024')
    // Uploads never overwrite; a clash lands under a suffixed name.
    expect(body.get('on_conflict')).toBe('rename')
  })

  it('authenticates the request', async () => {
    const { result } = renderHook(() => useUploadQueue())
    act(() => {
      result.current.enqueue([{ file: mkFile('a.pdf') }], 'books')
    })
    await waitFor(() => expect(sockets).toHaveLength(1))
    expect(sockets[0].headers.Authorization).toBe('Bearer tok')
  })

  it('limits how many upload at once', async () => {
    const { result } = renderHook(() => useUploadQueue())
    act(() => {
      result.current.enqueue(
        Array.from({ length: 7 }, (_, i) => ({ file: mkFile(`f${i}.pdf`) })),
        'books'
      )
    })
    // A large import must not open a socket per file.
    await waitFor(() => expect(sockets).toHaveLength(3))
    expect(result.current.counts.queued).toBe(4)

    act(() => sockets[0].succeed())
    await waitFor(() => expect(sockets).toHaveLength(4))
  })

  it('tracks per-file progress', async () => {
    const { result } = renderHook(() => useUploadQueue())
    act(() => {
      result.current.enqueue([{ file: mkFile('big.pdf') }], 'books')
    })
    await waitFor(() => expect(sockets).toHaveLength(1))

    act(() => sockets[0].progress(50, 200))
    await waitFor(() => expect(result.current.items[0].progress).toBeCloseTo(0.25))
  })

  it('keeps a failure attributable to its file, with the reason', async () => {
    const { result } = renderHook(() => useUploadQueue())
    act(() => {
      result.current.enqueue([{ file: mkFile('good.pdf') }, { file: mkFile('bad.mp3') }], 'books')
    })
    await waitFor(() => expect(sockets).toHaveLength(2))

    act(() => sockets[0].succeed('good.pdf'))
    act(() => sockets[1].fail(400, 'Unsupported file type'))

    await waitFor(() => expect(result.current.counts.error).toBe(1))
    const bad = result.current.items.find((i) => i.name === 'bad.mp3')
    // The whole point of per-file requests: one failure does not sink the batch,
    // and the user is told which file and why.
    expect(bad!.status).toBe('error')
    expect(bad!.error).toBe('Unsupported file type')
    expect(result.current.items.find((i) => i.name === 'good.pdf')!.status).toBe('done')
  })

  it('reports a network failure without a response body', async () => {
    const { result } = renderHook(() => useUploadQueue())
    act(() => {
      result.current.enqueue([{ file: mkFile('a.pdf') }], 'books')
    })
    await waitFor(() => expect(sockets).toHaveLength(1))

    act(() => sockets[0].networkError())
    await waitFor(() => expect(result.current.items[0].error).toBe('Network error'))
  })

  it('retries a single failed file', async () => {
    const { result } = renderHook(() => useUploadQueue())
    act(() => {
      result.current.enqueue([{ file: mkFile('a.pdf') }], 'books')
    })
    await waitFor(() => expect(sockets).toHaveLength(1))
    act(() => sockets[0].fail(500, 'Server error'))
    await waitFor(() => expect(result.current.items[0].status).toBe('error'))

    const id = result.current.items[0].id
    act(() => result.current.retry([id]))

    await waitFor(() => expect(sockets).toHaveLength(2))
    act(() => sockets[1].succeed('a.pdf'))
    await waitFor(() => expect(result.current.items[0].status).toBe('done'))
    expect(result.current.counts.error).toBe(0)
  })

  it('retries every failed file at once, leaving successes alone', async () => {
    const { result } = renderHook(() => useUploadQueue())
    act(() => {
      result.current.enqueue(
        [{ file: mkFile('a.pdf') }, { file: mkFile('b.pdf') }, { file: mkFile('c.pdf') }],
        'books'
      )
    })
    await waitFor(() => expect(sockets).toHaveLength(3))

    act(() => {
      sockets[0].succeed('a.pdf')
      sockets[1].fail(500, 'boom')
      sockets[2].fail(500, 'boom')
    })
    await waitFor(() => expect(result.current.counts.error).toBe(2))

    act(() => result.current.retryFailed())
    // Only the two failures are resent — a completed upload is not repeated.
    await waitFor(() => expect(sockets).toHaveLength(5))
    expect(result.current.counts.done).toBe(1)
  })

  it('sends a retried file once, even under StrictMode', async () => {
    // StrictMode runs state updaters twice: queueing from inside one would send
    // every retried file twice.
    const { result } = renderHook(() => useUploadQueue(), { wrapper: StrictMode })
    act(() => {
      result.current.enqueue([{ file: mkFile('a.pdf') }, { file: mkFile('b.pdf') }], 'books')
    })
    await waitFor(() => expect(sockets).toHaveLength(2))
    act(() => {
      sockets[0].fail(500, 'boom')
      sockets[1].fail(500, 'boom')
    })
    await waitFor(() => expect(result.current.counts.error).toBe(2))

    act(() => result.current.retry([result.current.items[0].id]))
    await waitFor(() => expect(sockets).toHaveLength(3))
    act(() => result.current.retryFailed())
    await waitFor(() => expect(sockets).toHaveLength(4))
    expect(sockets.slice(2).map((s) => (s.body as FormData).get('file'))).toEqual([
      expect.objectContaining({ name: 'a.pdf' }),
      expect.objectContaining({ name: 'b.pdf' }),
    ])

    // Give a duplicate send every chance to show up.
    await act(() => new Promise((resolve) => setTimeout(resolve, 20)))
    expect(sockets).toHaveLength(4)
    expect(result.current.counts.uploading).toBe(2)
  })

  it('cancels an in-flight upload', async () => {
    const { result } = renderHook(() => useUploadQueue())
    act(() => {
      result.current.enqueue([{ file: mkFile('a.pdf') }], 'books')
    })
    await waitFor(() => expect(sockets).toHaveLength(1))

    act(() => result.current.cancel(result.current.items[0].id))
    await waitFor(() => expect(result.current.items[0].status).toBe('cancelled'))
  })

  it('cancels a file that has not started yet', async () => {
    const { result } = renderHook(() => useUploadQueue())
    act(() => {
      result.current.enqueue(
        Array.from({ length: 5 }, (_, i) => ({ file: mkFile(`f${i}.pdf`) })),
        'books'
      )
    })
    await waitFor(() => expect(sockets).toHaveLength(3))

    const pending = result.current.items.find((i) => i.status === 'queued')
    act(() => result.current.cancel(pending!.id))

    await waitFor(() =>
      expect(result.current.items.find((i) => i.id === pending!.id)!.status).toBe('cancelled')
    )
    // It was never sent.
    expect(sockets).toHaveLength(3)
  })

  it('a cancelled upload can be retried', async () => {
    const { result } = renderHook(() => useUploadQueue())
    act(() => {
      result.current.enqueue([{ file: mkFile('a.pdf') }], 'books')
    })
    await waitFor(() => expect(sockets).toHaveLength(1))
    act(() => result.current.cancel(result.current.items[0].id))
    await waitFor(() => expect(result.current.items[0].status).toBe('cancelled'))

    act(() => result.current.retry([result.current.items[0].id]))
    await waitFor(() => expect(sockets).toHaveLength(2))
  })

  it('clears finished rows but keeps failures needing attention', async () => {
    const { result } = renderHook(() => useUploadQueue())
    act(() => {
      result.current.enqueue([{ file: mkFile('a.pdf') }, { file: mkFile('b.pdf') }], 'books')
    })
    await waitFor(() => expect(sockets).toHaveLength(2))
    act(() => {
      sockets[0].succeed('a.pdf')
      sockets[1].fail(400, 'nope')
    })
    await waitFor(() => expect(result.current.counts.done).toBe(1))

    act(() => result.current.clearCompleted())
    await waitFor(() => expect(result.current.items).toHaveLength(1))
    expect(result.current.items[0].status).toBe('error')
  })

  it('notifies the caller as each file finishes', async () => {
    const onFileDone = vi.fn()
    const { result } = renderHook(() => useUploadQueue({ onFileDone }))
    act(() => {
      result.current.enqueue([{ file: mkFile('a.pdf') }], 'books')
    })
    await waitFor(() => expect(sockets).toHaveLength(1))

    act(() => sockets[0].succeed('a.pdf'))
    // Lets the view refresh so an uploaded file appears without a manual reload.
    await waitFor(() => expect(onFileDone).toHaveBeenCalled())
  })

  describe('when the access token expires', () => {
    const SIGNED_OUT = 'Signed out - sign in again, then retry'
    const TOO_SLOW = 'Took too long to upload - the sign-in expired during the transfer'

    // POST /api/auth/refresh, held until the test settles it: `fresh` is the
    // new token, or null for a refresh the server refuses.
    function stubRefresh() {
      let settle!: (fresh: string | null) => void
      const pending = new Promise<string | null>((resolve) => {
        settle = resolve
      })
      const fetchMock = vi.fn(() =>
        pending.then((fresh) => ({
          ok: !!fresh,
          json: () => Promise.resolve(fresh ? { token: fresh } : null),
        }))
      )
      vi.stubGlobal('fetch', fetchMock)
      return {
        fetchMock,
        settle: (fresh: string | null) =>
          act(async () => {
            settle(fresh)
          }),
      }
    }

    // A token expiring `exp` seconds from now, issued `iat` seconds from now.
    const jwt = (exp: number, iat?: number) => {
      const now = Math.floor(Date.now() / 1000)
      const claims = { sub: '1', exp: now + exp, ...(iat === undefined ? {} : { iat: now + iat }) }
      return `h.${btoa(JSON.stringify(claims)).replace(/=+$/, '')}.s`
    }

    let unauthorized: ReturnType<typeof vi.fn<() => void>>
    beforeEach(() => {
      unauthorized = vi.fn<() => void>()
      window.addEventListener('grimoire:unauthorized', unauthorized)
    })
    afterEach(() => {
      window.removeEventListener('grimoire:unauthorized', unauthorized)
    })

    it('refreshes once and uploads the rest of the queue on the new token', async () => {
      const refresh = stubRefresh()
      const { result } = renderHook(() => useUploadQueue())
      act(() => {
        result.current.enqueue(
          Array.from({ length: 5 }, (_, i) => ({ file: mkFile(`f${i}.pdf`) })),
          'books'
        )
      })
      await waitFor(() => expect(sockets).toHaveLength(3))

      // All three in flight come back refused at once: they share one refresh.
      act(() => sockets.forEach((s) => s.expire()))
      await waitFor(() => expect(refresh.fetchMock).toHaveBeenCalledTimes(1))
      expect(sockets).toHaveLength(3)

      await refresh.settle('tok2')
      await waitFor(() => expect(sockets).toHaveLength(6))
      expect(sockets.slice(3).map((s) => s.headers.Authorization)).toEqual(
        Array(3).fill('Bearer tok2')
      )

      act(() => sockets.slice(3).forEach((s) => s.succeed()))
      await waitFor(() => expect(sockets).toHaveLength(8))
      expect(sockets[6].headers.Authorization).toBe('Bearer tok2')
      expect(sockets[7].headers.Authorization).toBe('Bearer tok2')
      act(() => sockets.slice(6).forEach((s) => s.succeed()))

      await waitFor(() => expect(result.current.counts.done).toBe(5))
      expect(result.current.counts.error).toBe(0)
      expect(refresh.fetchMock).toHaveBeenCalledTimes(1)
      expect(unauthorized).not.toHaveBeenCalled()
    })

    it('resends on a token another file already refreshed, without refreshing again', async () => {
      const refresh = stubRefresh()
      const { result } = renderHook(() => useUploadQueue())
      act(() => {
        result.current.enqueue([{ file: mkFile('a.pdf') }, { file: mkFile('b.pdf') }], 'books')
      })
      await waitFor(() => expect(sockets).toHaveLength(2))

      act(() => sockets[0].expire())
      await refresh.settle('tok2')
      await waitFor(() => expect(sockets).toHaveLength(3))

      // b.pdf went out on the old token before the refresh landed.
      act(() => sockets[1].expire())
      await waitFor(() => expect(sockets).toHaveLength(4))
      expect(sockets[3].headers.Authorization).toBe('Bearer tok2')
      expect(refresh.fetchMock).toHaveBeenCalledTimes(1)

      act(() => {
        sockets[2].succeed('a.pdf')
        sockets[3].succeed('b.pdf')
      })
      await waitFor(() => expect(result.current.counts.done).toBe(2))
    })

    it('fails the rest as signed out when the refresh fails, and says so once', async () => {
      const refresh = stubRefresh()
      const { result } = renderHook(() => useUploadQueue())
      act(() => {
        result.current.enqueue(
          Array.from({ length: 5 }, (_, i) => ({ file: mkFile(`f${i}.pdf`) })),
          'books'
        )
      })
      await waitFor(() => expect(sockets).toHaveLength(3))

      act(() => {
        sockets[0].expire()
        sockets[1].expire()
      })
      await refresh.settle(null)

      // The two refused and the two never started; f2.pdf is still in flight.
      await waitFor(() => expect(result.current.counts.error).toBe(4))
      const byName = (n: string) => result.current.items.find((i) => i.name === n)!
      for (const name of ['f0.pdf', 'f1.pdf', 'f3.pdf', 'f4.pdf']) {
        expect(byName(name).error).toBe(SIGNED_OUT)
      }
      expect(byName('f2.pdf').status).toBe('uploading')
      expect(unauthorized).toHaveBeenCalledTimes(1)
      // Nothing more is sent on a session that is over.
      expect(sockets).toHaveLength(3)

      // The one still in flight is refused too: no second refresh, no second event.
      act(() => sockets[2].expire())
      await waitFor(() => expect(byName('f2.pdf').error).toBe(SIGNED_OUT))
      expect(refresh.fetchMock).toHaveBeenCalledTimes(1)
      expect(unauthorized).toHaveBeenCalledTimes(1)
      expect(result.current.inFlight).toBe(0)
    })

    it('signs out a file refused again after the refresh', async () => {
      const refresh = stubRefresh()
      const { result } = renderHook(() => useUploadQueue())
      act(() => {
        result.current.enqueue([{ file: mkFile('a.pdf') }], 'books')
      })
      await waitFor(() => expect(sockets).toHaveLength(1))

      act(() => sockets[0].expire())
      await refresh.settle('tok2')
      await waitFor(() => expect(sockets).toHaveLength(2))

      act(() => sockets[1].fail(401, 'Session ended'))
      await waitFor(() => expect(result.current.items[0].error).toBe(SIGNED_OUT))
      expect(refresh.fetchMock).toHaveBeenCalledTimes(1)
      expect(unauthorized).toHaveBeenCalledTimes(1)
    })

    it('signs out without a refresh when there was no token to refresh', async () => {
      const refresh = stubRefresh()
      setAccessToken(null)
      const { result } = renderHook(() => useUploadQueue())
      act(() => {
        result.current.enqueue([{ file: mkFile('a.pdf') }], 'books')
      })
      await waitFor(() => expect(sockets).toHaveLength(1))

      act(() => sockets[0].fail(401, 'Not authenticated'))
      await waitFor(() => expect(result.current.items[0].error).toBe(SIGNED_OUT))
      expect(refresh.fetchMock).not.toHaveBeenCalled()
      expect(unauthorized).toHaveBeenCalledTimes(1)
    })

    it('refreshes before sending a file on a token about to run out', async () => {
      const refresh = stubRefresh()
      setAccessToken(jwt(-10))
      const { result } = renderHook(() => useUploadQueue())
      act(() => {
        result.current.enqueue([{ file: mkFile('a.pdf') }, { file: mkFile('b.pdf') }], 'books')
      })
      await waitFor(() => expect(refresh.fetchMock).toHaveBeenCalledTimes(1))
      // Not sent on a token the server would refuse after the whole transfer.
      expect(sockets).toHaveLength(0)
      expect(result.current.counts.uploading).toBe(2)

      await refresh.settle('tok2')
      await waitFor(() => expect(sockets).toHaveLength(2))
      expect(sockets.map((s) => s.headers.Authorization)).toEqual(['Bearer tok2', 'Bearer tok2'])
    })

    it('does not refresh ahead of a token with time to spare', async () => {
      const refresh = stubRefresh()
      setAccessToken(jwt(1800))
      const { result } = renderHook(() => useUploadQueue())
      act(() => {
        result.current.enqueue([{ file: mkFile('a.pdf') }], 'books')
      })
      await waitFor(() => expect(sockets).toHaveLength(1))
      expect(refresh.fetchMock).not.toHaveBeenCalled()
    })

    it('sends on the old token when an early refresh fails, then refreshes on a 401', async () => {
      const early = stubRefresh()
      const stale = jwt(20)
      setAccessToken(stale)
      const { result } = renderHook(() => useUploadQueue())
      act(() => {
        result.current.enqueue([{ file: mkFile('a.pdf') }], 'books')
      })
      // Refused (say, rate-limited) while the token still has seconds left.
      await early.settle(null)
      await waitFor(() => expect(sockets).toHaveLength(1))
      expect(sockets[0].headers.Authorization).toBe(`Bearer ${stale}`)

      // The 401 still gets a real refresh of its own.
      const late = stubRefresh()
      act(() => sockets[0].expire())
      await waitFor(() => expect(late.fetchMock).toHaveBeenCalledTimes(1))
      await late.settle('tok2')
      await waitFor(() => expect(sockets).toHaveLength(2))
      expect(sockets[1].headers.Authorization).toBe('Bearer tok2')

      act(() => sockets[1].succeed('a.pdf'))
      await waitFor(() => expect(result.current.items[0].status).toBe('done'))
      expect(early.fetchMock).toHaveBeenCalledTimes(1)
      expect(unauthorized).not.toHaveBeenCalled()
    })

    it('signs out at once when an early refresh fails on a token already expired', async () => {
      const refresh = stubRefresh()
      setAccessToken(jwt(-10))
      const { result } = renderHook(() => useUploadQueue())
      act(() => {
        result.current.enqueue([{ file: mkFile('a.pdf') }, { file: mkFile('b.pdf') }], 'books')
      })
      await refresh.settle(null)

      await waitFor(() => expect(result.current.counts.error).toBe(2))
      expect(result.current.items.map((i) => i.error)).toEqual([SIGNED_OUT, SIGNED_OUT])
      // Neither file is uploaded whole just to be refused.
      expect(sockets).toHaveLength(0)
      // But the app is not sent to the sign-in screen: no server refused
      // anything, and the refresh may have failed on the network or the rate
      // limit. The 401 path (above) is the one that tells it.
      expect(unauthorized).not.toHaveBeenCalled()
      expect(result.current.inFlight).toBe(0)
    })

    it('refreshes again rather than resend on a token too close to expiry', async () => {
      let now = Date.now()
      const clock = vi.spyOn(Date, 'now').mockImplementation(() => now)
      try {
        const refresh = stubRefresh()
        const { result } = renderHook(() => useUploadQueue())
        act(() => {
          result.current.enqueue([{ file: mkFile('long.pdf') }, { file: mkFile('b.pdf') }], 'books')
        })
        await waitFor(() => expect(sockets).toHaveLength(2))

        // Ten minutes in, b.pdf is refused; its refresh returns a token with
        // a minute left.
        now += 10 * 60_000
        const nearlyDone = jwt(60)
        act(() => sockets[1].expire())
        await refresh.settle(nearlyDone)
        await waitFor(() => expect(sockets).toHaveLength(3))

        // long.pdf, ten minutes in flight, is refused next. A minute would not
        // see it through another ten-minute transfer: it gets a fresh token.
        const second = stubRefresh()
        act(() => sockets[0].expire())
        await waitFor(() => expect(second.fetchMock).toHaveBeenCalledTimes(1))
        await second.settle('tok3')
        await waitFor(() => expect(sockets).toHaveLength(4))
        expect(sockets[3].headers.Authorization).toBe('Bearer tok3')

        act(() => {
          sockets[2].succeed('b.pdf')
          sockets[3].succeed('long.pdf')
        })
        await waitFor(() => expect(result.current.counts.done).toBe(2))
      } finally {
        clock.mockRestore()
      }
    })

    it('resends on the token in hand when a refresh for a longer one fails', async () => {
      let now = Date.now()
      const clock = vi.spyOn(Date, 'now').mockImplementation(() => now)
      try {
        const refresh = stubRefresh()
        const { result } = renderHook(() => useUploadQueue())
        act(() => {
          result.current.enqueue([{ file: mkFile('long.pdf') }, { file: mkFile('b.pdf') }], 'books')
        })
        await waitFor(() => expect(sockets).toHaveLength(2))

        // b.pdf is refused ten minutes in; its refresh returns a token with
        // five minutes left.
        now += 10 * 60_000
        const shortLived = jwt(300)
        act(() => sockets[1].expire())
        await refresh.settle(shortLived)
        await waitFor(() => expect(sockets).toHaveLength(3))

        // long.pdf is refused next and asks for a longer token, but that
        // refresh fails: the session is not ended, and the file goes out on
        // the token it already has.
        const second = stubRefresh()
        act(() => sockets[0].expire())
        await waitFor(() => expect(second.fetchMock).toHaveBeenCalledTimes(1))
        await second.settle(null)
        await waitFor(() => expect(sockets).toHaveLength(4))
        expect(sockets[3].headers.Authorization).toBe(`Bearer ${shortLived}`)
        expect(unauthorized).not.toHaveBeenCalled()

        act(() => {
          sockets[2].succeed('b.pdf')
          sockets[3].succeed('long.pdf')
        })
        await waitFor(() => expect(result.current.counts.done).toBe(2))
      } finally {
        clock.mockRestore()
      }
    })

    it('fails the file and frees its slot when the refresh itself rejects', async () => {
      const original = Object.getOwnPropertyDescriptor(navigator, 'locks')
      Object.defineProperty(navigator, 'locks', {
        value: { request: () => Promise.reject(new Error('lock lost')) },
        configurable: true,
      })
      try {
        const refresh = stubRefresh()
        const { result } = renderHook(() => useUploadQueue())
        act(() => {
          result.current.enqueue([{ file: mkFile('a.pdf') }], 'books')
        })
        await waitFor(() => expect(sockets).toHaveLength(1))

        act(() => sockets[0].expire())
        await waitFor(() => expect(result.current.items[0].error).toBe(SIGNED_OUT))
        expect(refresh.fetchMock).not.toHaveBeenCalled()
        expect(result.current.inFlight).toBe(0)

        // The slot came back: a new file starts.
        act(() => {
          result.current.enqueue([{ file: mkFile('b.pdf') }], 'books')
        })
        await waitFor(() => expect(sockets).toHaveLength(2))
      } finally {
        if (original) Object.defineProperty(navigator, 'locks', original)
        else delete (navigator as { locks?: unknown }).locks
      }
    })

    it('fails only the file when its transfer outlasts a fresh token', async () => {
      const refresh = stubRefresh()
      const { result } = renderHook(() => useUploadQueue())
      act(() => {
        result.current.enqueue([{ file: mkFile('huge.pdf') }, { file: mkFile('b.pdf') }], 'books')
      })
      await waitFor(() => expect(sockets).toHaveLength(2))

      act(() => sockets[0].expire())
      await refresh.settle('tok2')
      await waitFor(() => expect(sockets).toHaveLength(3))

      // Expired again: the transfer took longer than a whole token lifetime.
      act(() => sockets[2].expire())
      const huge = () => result.current.items.find((i) => i.name === 'huge.pdf')!
      await waitFor(() => expect(huge().error).toBe(TOO_SLOW))
      expect(huge().status).toBe('error')
      // The session is fine: no sign-out, and the rest of the queue carries on.
      expect(unauthorized).not.toHaveBeenCalled()
      act(() => sockets[1].succeed('b.pdf'))
      await waitFor(() => expect(result.current.counts.done).toBe(1))
      expect(result.current.inFlight).toBe(0)
    })

    it('does not refresh before every file on a short-lived token', async () => {
      const refresh = stubRefresh()
      // A one-minute token issued just now: a fixed one-minute margin would
      // call it "about to expire" from the moment it was issued.
      setAccessToken(jwt(60, 0))
      const { result } = renderHook(() => useUploadQueue())
      act(() => {
        result.current.enqueue(
          Array.from({ length: 4 }, (_, i) => ({ file: mkFile(`f${i}.pdf`) })),
          'books'
        )
      })
      await waitFor(() => expect(sockets).toHaveLength(3))
      act(() => sockets[0].succeed())
      await waitFor(() => expect(sockets).toHaveLength(4))
      act(() => sockets.slice(1).forEach((s) => s.succeed()))

      await waitFor(() => expect(result.current.counts.done).toBe(4))
      expect(refresh.fetchMock).not.toHaveBeenCalled()
    })

    it('does not refresh again a token that looks expired as soon as it arrives', async () => {
      const refresh = stubRefresh()
      setAccessToken(jwt(-10))
      // A clock running ahead of the server's: even the fresh token looks
      // about to expire.
      const skewed = jwt(5)
      const { result } = renderHook(() => useUploadQueue())
      act(() => {
        result.current.enqueue(
          Array.from({ length: 4 }, (_, i) => ({ file: mkFile(`f${i}.pdf`) })),
          'books'
        )
      })
      await refresh.settle(skewed)
      await waitFor(() => expect(sockets).toHaveLength(3))

      act(() => sockets[0].succeed())
      await waitFor(() => expect(sockets).toHaveLength(4))
      expect(sockets[3].headers.Authorization).toBe(`Bearer ${skewed}`)
      expect(refresh.fetchMock).toHaveBeenCalledTimes(1)
    })

    it('does not send a file waiting on an early refresh once the session has ended', async () => {
      const refresh = stubRefresh()
      const { result } = renderHook(() => useUploadQueue())
      act(() => {
        result.current.enqueue([{ file: mkFile('a.pdf') }], 'books')
      })
      await waitFor(() => expect(sockets).toHaveLength(1))
      act(() => sockets[0].expire())
      await waitFor(() => expect(refresh.fetchMock).toHaveBeenCalledTimes(1))

      // b.pdf starts on a token with seconds left, so it waits on the same refresh.
      setAccessToken(jwt(30))
      act(() => {
        result.current.enqueue([{ file: mkFile('b.pdf') }], 'books')
      })
      await waitFor(() => expect(result.current.items[1].status).toBe('uploading'))

      await refresh.settle(null)
      await waitFor(() => expect(result.current.counts.error).toBe(2))
      expect(result.current.items[1].error).toBe(SIGNED_OUT)
      expect(sockets).toHaveLength(1)
      expect(unauthorized).toHaveBeenCalledTimes(1)
    })

    it('signs out without a refresh when the user signed out while the file was in flight', async () => {
      const refresh = stubRefresh()
      const { result } = renderHook(() => useUploadQueue())
      act(() => {
        result.current.enqueue([{ file: mkFile('a.pdf') }], 'books')
      })
      await waitFor(() => expect(sockets).toHaveLength(1))

      setAccessToken(null)
      act(() => sockets[0].expire())
      await waitFor(() => expect(result.current.items[0].error).toBe(SIGNED_OUT))
      expect(refresh.fetchMock).not.toHaveBeenCalled()
    })

    it('cancels a file waiting on the refresh, freeing its slot', async () => {
      const refresh = stubRefresh()
      const { result } = renderHook(() => useUploadQueue())
      act(() => {
        result.current.enqueue(
          Array.from({ length: 4 }, (_, i) => ({ file: mkFile(`f${i}.pdf`) })),
          'books'
        )
      })
      await waitFor(() => expect(sockets).toHaveLength(3))

      act(() => sockets[0].expire())
      await waitFor(() => expect(refresh.fetchMock).toHaveBeenCalledTimes(1))
      act(() => result.current.cancel(result.current.items[0].id))

      await waitFor(() => expect(result.current.items[0].status).toBe('cancelled'))
      // The fourth file takes the slot it gave up.
      await waitFor(() => expect(sockets).toHaveLength(4))

      await refresh.settle('tok2')
      // The refresh landing does not resurrect the cancelled file.
      expect(sockets).toHaveLength(4)
      expect(result.current.items[0].status).toBe('cancelled')
    })

    it('cancels everything, including files waiting on the refresh', async () => {
      const refresh = stubRefresh()
      const { result } = renderHook(() => useUploadQueue())
      act(() => {
        result.current.enqueue([{ file: mkFile('a.pdf') }, { file: mkFile('b.pdf') }], 'books')
      })
      await waitFor(() => expect(sockets).toHaveLength(2))

      act(() => sockets[0].expire())
      await waitFor(() => expect(refresh.fetchMock).toHaveBeenCalledTimes(1))
      act(() => result.current.cancelAll())
      await waitFor(() => expect(result.current.counts.cancelled).toBe(2))

      await refresh.settle('tok2')
      expect(sockets).toHaveLength(2)

      // Every slot came back: a full batch starts at once.
      act(() => {
        result.current.enqueue(
          Array.from({ length: 3 }, (_, i) => ({ file: mkFile(`n${i}.pdf`) })),
          'books'
        )
      })
      await waitFor(() => expect(sockets).toHaveLength(5))
    })
  })

  it('ignores an empty selection', () => {
    const { result } = renderHook(() => useUploadQueue())
    act(() => {
      result.current.enqueue([], 'books')
    })
    expect(result.current.items).toHaveLength(0)
    expect(sockets).toHaveLength(0)
  })
})
