import { useCallback, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { getAccessToken, refreshAccessToken } from '../api'
import { accessTokenExpiry, accessTokenIssuedAt } from '../api/accessToken'

// How many uploads run at once. Enough to keep a fast link busy without opening
// so many sockets that a large import starves the rest of the app — and each one
// streams a whole file, so the browser's per-host connection limit is the real
// ceiling anyway.
const CONCURRENCY = 3

// A file whose token expires within this long is not sent on it: the token is
// refreshed first. The server reads the whole request body before it checks the
// token, so a file sent on a stale one is only rejected once it has all been
// transferred. A short-lived token gets a quarter of its lifetime instead, so a
// server set to one-minute tokens does not refresh before every file: the
// refresh endpoint is rate-limited.
const REFRESH_MARGIN_MS = 60_000

let nextId = 0

export type UploadStatus = 'queued' | 'uploading' | 'done' | 'error' | 'cancelled'

export interface UploadItem {
  id: string
  file: File
  name: string
  size: number
  relativeDir: string
  destination: string
  status: UploadStatus
  progress: number
  error: string | null
  landedAs?: string
}

export interface UploadEntry {
  file: File
  relativeDir?: string
}

interface UploadQueueOptions {
  onFileDone?: () => void
}

function tokenExpiresSoon(): boolean {
  const expiry = accessTokenExpiry()
  if (expiry === null) return false
  const issued = accessTokenIssuedAt()
  const margin =
    issued === null ? REFRESH_MARGIN_MS : Math.min(REFRESH_MARGIN_MS, (expiry - issued) / 4)
  return expiry - Date.now() < margin
}

// Whether the current token has longer than `ms` left. One whose expiry can't
// be read is given the benefit of the doubt.
function tokenOutlasts(ms: number): boolean {
  const expiry = accessTokenExpiry()
  return expiry === null || expiry - Date.now() > ms
}

// What the server said when it refused a file with a 401.
interface Refusal {
  // The token the file went out with.
  sentWith: string | null
  // Whether this was already the file's second attempt.
  retried: boolean
  // Whether the server said the token had expired (X-Token-Expired).
  expired: boolean
  // How long the attempt took, in milliseconds.
  took: number
}

function tokenExpired(): boolean {
  const expiry = accessTokenExpiry()
  return expiry !== null && expiry <= Date.now()
}

/**
 * A queue of file uploads with per-file status, progress, and retry.
 *
 * Uploads are sent one request per file rather than one request per batch. A
 * batch request would make 200 files succeed or fail together, and a failure at
 * file 40 would leave the user with no idea which ones landed. Per-file requests
 * mean a failure is isolated, attributable, and retryable on its own.
 *
 * `XMLHttpRequest` rather than `fetch`, solely because it reports upload
 * progress — `fetch` has no equivalent for request bodies in any shipping
 * browser, and a multi-hundred-megabyte book with no progress bar looks hung.
 *
 * Going around the API client means doing its token handling here too. A large
 * queue easily outlives a 30-minute access token, and an idle tab has nothing
 * else refreshing it, so a file whose token has aged out (a 401) gets a fresh
 * one from the client's shared refresh and is sent again, once. If the refresh
 * fails the session is over: the rest of the queue fails as signed out and the
 * app is told, as the client does for any request. A file whose transfer takes
 * longer than a whole token lifetime fails on its own, as too slow.
 */
export function useUploadQueue({ onFileDone }: UploadQueueOptions = {}) {
  const { t } = useTranslation()
  const [items, setItems] = useState<UploadItem[]>([])
  // The rows as last set. Every change goes through `update`, which keeps this
  // in step, so `retry` can read the rows it re-queues here rather than queue
  // them from inside a state updater - which React runs lazily, and twice under
  // StrictMode.
  const rows = useRef<UploadItem[]>([])
  const active = useRef(new Map<string, XMLHttpRequest>())
  const queue = useRef<UploadItem[]>([])
  const running = useRef(0)
  // Files holding a concurrency slot while they wait on a token refresh. A
  // cancel takes the file out; the refresh, when it lands, then leaves it be.
  const waiting = useRef(new Set<string>())
  // Set once a refresh has failed, so files still in flight that come back 401
  // do not each try another, and the app hears about it once.
  const signedOut = useRef(false)
  // A token a refresh just returned that already looks about to expire: a
  // clock running ahead of the server's, or a lifetime shorter than the margin.
  // Refreshing it ahead of each file would only hit the rate limit, so it is
  // sent as is and a 401 decides.
  const noEarlyRefresh = useRef<string | null>(null)
  const doneCb = useRef(onFileDone)
  doneCb.current = onFileDone
  const tRef = useRef(t)
  tRef.current = t

  const update = useCallback((change: (prev: UploadItem[]) => UploadItem[]) => {
    rows.current = change(rows.current)
    setItems(rows.current)
  }, [])

  const patch = useCallback(
    (id: string, changes: Partial<UploadItem>) => {
      update((prev) => prev.map((it) => (it.id === id ? { ...it, ...changes } : it)))
    },
    [update]
  )

  // Release a file's concurrency slot and start whatever is next.
  const finish = useCallback(() => {
    running.current -= 1
    pump()
  }, []) // eslint-disable-line react-hooks/exhaustive-deps -- `pump` is defined below and stable

  // Run `then` once a token refresh settles, unless the file was cancelled
  // while it waited. Concurrent callers share the client's single refresh.
  const afterRefresh = useCallback((id: string, then: (token: string | null) => void) => {
    waiting.current.add(id)
    void refreshAccessToken()
      // It resolves null on failure, but a rejection must not strand the slot.
      .catch(() => null)
      .then((token) => {
        if (token && tokenExpiresSoon()) noEarlyRefresh.current = token
        if (waiting.current.delete(id)) then(token)
      })
  }, [])

  // The session is over: fail this file and everything still queued as signed
  // out, release its slot, and - when `tellApp` - tell the app (which shows the
  // sign-in screen), once.
  const endSession = useCallback(
    (id: string, tellApp = true) => {
      const ids = new Set([id, ...queue.current.map((it) => it.id)])
      queue.current = []
      const error = tRef.current('files.uploadSignedOut')
      update((prev) => prev.map((it) => (ids.has(it.id) ? { ...it, status: 'error', error } : it)))
      if (tellApp && !signedOut.current) {
        signedOut.current = true
        window.dispatchEvent(new CustomEvent('grimoire:unauthorized'))
      }
      finish()
    },
    [update, finish]
  )

  const send = useCallback(
    (item: UploadItem, retried = false) => {
      const xhr = new XMLHttpRequest()
      active.current.set(item.id, xhr)
      patch(item.id, { status: 'uploading', progress: 0, error: null })

      const form = new FormData()
      form.append('destination', item.destination)
      form.append('relative_dir', item.relativeDir || '')
      form.append('on_conflict', 'rename')
      form.append('file', item.file, item.name)

      const token = getAccessToken()
      const startedAt = Date.now()

      xhr.upload.onprogress = (e) => {
        if (e.lengthComputable) patch(item.id, { progress: e.loaded / e.total })
      }

      xhr.onload = () => {
        active.current.delete(item.id)
        if (xhr.status === 401) {
          const expired = xhr.getResponseHeader('X-Token-Expired') === '1'
          unauthorized(item, { sentWith: token, retried, expired, took: Date.now() - startedAt })
          return
        }
        if (xhr.status >= 200 && xhr.status < 300) {
          let landedAs = item.name
          try {
            landedAs = JSON.parse(xhr.responseText)?.name || item.name
          } catch {
            // A success with an unparseable body still moved the file; the name
            // is cosmetic here.
          }
          patch(item.id, { status: 'done', progress: 1, landedAs })
        } else {
          let detail = `Upload failed (${xhr.status})`
          try {
            detail = JSON.parse(xhr.responseText)?.detail || detail
          } catch {
            /* keep the status-based message */
          }
          patch(item.id, { status: 'error', error: detail })
        }
        doneCb.current?.()
        finish()
      }

      xhr.onerror = () => {
        active.current.delete(item.id)
        // A network-level failure carries no body; say so plainly rather than
        // reporting an empty error.
        patch(item.id, { status: 'error', error: 'Network error' })
        finish()
      }

      xhr.onabort = () => {
        active.current.delete(item.id)
        patch(item.id, { status: 'cancelled', error: null })
        finish()
      }

      xhr.open('POST', '/api/files/upload')
      if (token) xhr.setRequestHeader('Authorization', `Bearer ${token}`)
      xhr.send(form)
    },
    // `send` and `unauthorized` call each other: the two are mutually
    // recursive, so neither can list the other.
    [patch, finish] // eslint-disable-line react-hooks/exhaustive-deps
  )

  // A 401: the token the file went out with was refused.
  const unauthorized = useCallback(
    (item: UploadItem, { sentWith, retried, expired, took }: Refusal) => {
      if (signedOut.current) return endSession(item.id)
      if (retried) {
        // Refused again on a token that was fresh when it went out. Expired
        // again means this one transfer outlasted a whole token lifetime (a
        // huge file on a slow link): fail the file, not the session, which is
        // still good.
        if (!expired) return endSession(item.id)
        patch(item.id, { status: 'error', error: tRef.current('files.uploadTokenExpired') })
        finish()
        return
      }
      // Never signed in, or signed out since: nothing to refresh.
      const current = getAccessToken()
      if (!sentWith || !current) return endSession(item.id)
      // Another file refreshed the token while this one was in flight. Reuse it
      // only if it will outlive another transfer as long as this one took;
      // otherwise get a fresher one. If that refresh fails, the token in hand
      // was never refused, so the file still goes out on it while it is valid.
      if (current !== sentWith) {
        if (tokenOutlasts(took)) return send(item, true)
        return afterRefresh(item.id, (fresh) =>
          fresh || !tokenExpired() ? send(item, true) : endSession(item.id)
        )
      }
      afterRefresh(item.id, (fresh) => (fresh ? send(item, true) : endSession(item.id)))
    },
    [send, patch, endSession, finish, afterRefresh]
  )

  // Send a file, refreshing first when its token is about to run out.
  const start = useCallback(
    (item: UploadItem) => {
      if (getAccessToken() === noEarlyRefresh.current || !tokenExpiresSoon()) return send(item)
      patch(item.id, { status: 'uploading', progress: 0, error: null })
      afterRefresh(item.id, (fresh) => {
        // Another file ended the session while this one waited.
        if (signedOut.current) return endSession(item.id)
        // A token already past its expiry would only be refused after the
        // whole transfer, and the refresh that could replace it just failed.
        // The app is not told: no server has refused anything yet, and the
        // refresh may have failed on the network or the rate limit rather than
        // an ended session. Its next request finds out which.
        if (!fresh && tokenExpired()) return endSession(item.id, false)
        // Otherwise send: on the new token, or on the old one while it has a
        // few seconds left, where a 401 then gets a refresh of its own.
        send(item)
      })
    },
    [send, patch, endSession, afterRefresh]
  )

  // Start as many queued uploads as the concurrency budget allows.
  const pump = useCallback(() => {
    while (running.current < CONCURRENCY && queue.current.length) {
      const item = queue.current.shift() as UploadItem
      running.current += 1
      start(item)
    }
  }, [start])

  /**
   * Add files to the queue.
   *
   * `entries` is `[{ file, relativeDir }]` — `relativeDir` comes from a folder
   * drop (`webkitRelativePath` minus the file name) and is empty for a plain
   * file selection.
   */
  const enqueue = useCallback(
    (entries: UploadEntry[], destination: string) => {
      const added = entries.map(({ file, relativeDir }): UploadItem => ({
        id: `u${nextId++}`,
        file,
        name: file.name,
        size: file.size,
        relativeDir: relativeDir || '',
        destination,
        status: 'queued',
        progress: 0,
        error: null,
      }))
      update((prev) => [...prev, ...added])
      // Queuing more means someone is signed in to queue it.
      signedOut.current = false
      queue.current.push(...added)
      pump()
      return added.length
    },
    [pump, update]
  )

  // Put the failed or cancelled rows `pick` chooses back in the queue, keeping
  // their place in the list.
  const requeue = useCallback(
    (pick: (it: UploadItem) => boolean) => {
      const ids = new Set(
        rows.current
          .filter((it) => (it.status === 'error' || it.status === 'cancelled') && pick(it))
          .map((it) => it.id)
      )
      // Retrying means someone is signed in to retry.
      signedOut.current = false
      update((prev) =>
        prev.map((it) =>
          ids.has(it.id) ? { ...it, status: 'queued', progress: 0, error: null } : it
        )
      )
      queue.current.push(...rows.current.filter((it) => ids.has(it.id)))
      pump()
    },
    [pump, update]
  )

  /** Re-queue the failed items, keeping their place in the list. */
  const retry = useCallback((ids: string[]) => requeue((it) => ids.includes(it.id)), [requeue])

  const retryFailed = useCallback(() => requeue(() => true), [requeue])

  const cancel = useCallback(
    (id: string) => {
      const xhr = active.current.get(id)
      if (xhr) {
        xhr.abort()
        return
      }
      // Waiting on a token refresh: it holds a slot but has nothing to abort.
      if (waiting.current.delete(id)) {
        patch(id, { status: 'cancelled', error: null })
        finish()
        return
      }
      // Not yet started: drop it from the pending queue.
      queue.current = queue.current.filter((it) => it.id !== id)
      update((prev) =>
        prev.map((it) =>
          it.id === id && it.status === 'queued' ? { ...it, status: 'cancelled' } : it
        )
      )
    },
    [patch, finish, update]
  )

  const cancelAll = useCallback(() => {
    queue.current = []
    running.current -= waiting.current.size
    waiting.current.clear()
    active.current.forEach((xhr) => xhr.abort())
    update((prev) =>
      prev.map((it) =>
        it.status === 'queued' || it.status === 'uploading' ? { ...it, status: 'cancelled' } : it
      )
    )
  }, [update])

  /** Drop finished rows, keeping anything still in flight or needing attention. */
  const clearCompleted = useCallback(() => {
    update((prev) => prev.filter((it) => it.status !== 'done'))
  }, [update])

  const counts = items.reduce<Record<UploadStatus, number>>(
    (acc, it) => {
      acc[it.status] = (acc[it.status] || 0) + 1
      return acc
    },
    { queued: 0, uploading: 0, done: 0, error: 0, cancelled: 0 }
  )
  const inFlight = counts.queued + counts.uploading

  return {
    items,
    counts,
    inFlight,
    enqueue,
    retry,
    retryFailed,
    cancel,
    cancelAll,
    clearCompleted,
  }
}

export default useUploadQueue
