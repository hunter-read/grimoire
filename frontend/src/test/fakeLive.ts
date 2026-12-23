import { act } from '@testing-library/react'
import { setAccessToken } from '../api/accessToken'
import { restartLive, type LiveEvent } from '../lib/liveEvents'

/** Stands in for the browser's EventSource, spoken for by the test. */
export class FakeStream {
  static opened: FakeStream[] = []
  closed = false
  onmessage: ((message: { data: string }) => void) | null = null
  onerror: (() => void) | null = null

  constructor(readonly url: string) {
    FakeStream.opened.push(this)
  }
  close() {
    this.closed = true
  }
  say(data: string) {
    if (!this.closed) this.onmessage?.({ data })
  }
}

/** Give the tab a stream to open, and somebody signed in to open it as. */
export function installLive(token = 'token'): void {
  FakeStream.opened = []
  globalThis.EventSource = FakeStream as unknown as typeof EventSource
  setAccessToken(token)
}

export function uninstallLive(): void {
  setAccessToken(null)
  Reflect.deleteProperty(globalThis, 'EventSource')
  restartLive()
}

/** The streams still open. */
export const openStreams = () => FakeStream.opened.filter((stream) => !stream.closed)

/** Say these events over the open stream. */
export function tell(...events: LiveEvent[]): void {
  act(() => {
    for (const event of events) openStreams().at(-1)?.say(JSON.stringify(event))
  })
}

/** The server's first word, after which the stream counts as working. */
export const sayHello = (...events: LiveEvent[]) => tell({ type: 'hello' }, ...events)
