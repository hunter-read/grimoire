import { useCallback, useState } from 'react'
import useLiveUpdates from './useLiveUpdates'

/**
 * Whether a scan has changed what a page of the library shows, for one that
 * offers to load it again rather than moving things under the reader.
 *
 * A scan says only that the library changed, which may be another part of it,
 * so `isStale` looks: it asks the server and compares the answer with what is
 * on screen. The page calls the second function once it has loaded again.
 */
export default function useOutdated(isStale: () => Promise<boolean>): [boolean, () => void] {
  const [outdated, setOutdated] = useState(false)
  useLiveUpdates(
    (event) => event.type === 'library.updated',
    async () => setOutdated(await isStale())
  )
  return [outdated, useCallback(() => setOutdated(false), [])]
}
