import { useEffect, useRef, useState } from 'react'
import { listenLive, liveStatus, type JobStatusType, type LiveEvent } from '../lib/liveEvents'

/**
 * A background job's status as live updates tell it: `onStatus` gets the latest
 * one and each after it. Returns whether they are telling it, and so whether the
 * page can leave off polling.
 */
export default function useLiveStatus(
  type: JobStatusType,
  onStatus: (status: NonNullable<LiveEvent['status']>) => void
): boolean {
  const [told, setTold] = useState(() => !!liveStatus(type))
  const latest = useRef(onStatus)
  latest.current = onStatus

  useEffect(() => {
    const now = liveStatus(type)
    setTold(!!now)
    if (now) latest.current(now)
    return listenLive({
      onEvent: (event) => {
        if (event.type !== type || !event.status) return
        setTold(true)
        latest.current(event.status)
      },
      onLive: (live) => {
        if (!live) setTold(false)
      },
    })
  }, [type])

  return told
}
