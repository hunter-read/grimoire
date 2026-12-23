import { useCallback, useEffect, useRef, useState } from 'react'
import { campaigns } from '../../../api'
import useLiveUpdates from '../../../hooks/useLiveUpdates'
import { isOwnChange } from '../../../lib/liveEvents'
import type { GameSession } from './sessionWhen'

export type SessionsTab = 'open' | 'past'

// The past grows for as long as the campaign runs, so it comes a page at a time.
export const PAST_PAGE = 20
// All that can be ahead at once.
const OPEN_LIMIT = 200

/**
 * A campaign's sessions, those ahead or the past ones. Kept current: somebody
 * else signing up shows without a reload.
 */
export default function useGameSessions(campaignId: string, tab: SessionsTab) {
  const [sessions, setSessions] = useState<GameSession[] | null>(null)
  const [total, setTotal] = useState(0)
  const [failed, setFailed] = useState(false)
  // How many are on screen, so a refresh of the past asks for as many again.
  const wanted = useRef(PAST_PAGE)
  // The latest request; an older one's answer is dropped.
  const latest = useRef(0)

  const load = useCallback(async () => {
    const request = ++latest.current
    try {
      const found = await campaigns.listGameSessions(
        campaignId,
        tab,
        0,
        tab === 'open' ? OPEN_LIMIT : Math.min(wanted.current, OPEN_LIMIT)
      )
      if (request !== latest.current) return
      setFailed(false)
      setTotal(found.total)
      setSessions((shown) =>
        // Past the most one request brings, keep those further back.
        found.sessions.length === OPEN_LIMIT && shown && shown.length > OPEN_LIMIT
          ? [...found.sessions, ...shown.slice(OPEN_LIMIT)]
          : found.sessions
      )
    } catch {
      if (request === latest.current) setFailed(true)
    }
  }, [campaignId, tab])

  useEffect(() => {
    wanted.current = PAST_PAGE
    setSessions(null)
    void load()
    return () => {
      latest.current += 1
    }
  }, [load])

  useLiveUpdates(
    (event) =>
      event.type === 'game_sessions.updated' &&
      event.campaign_id === campaignId &&
      !isOwnChange(event),
    load
  )

  const loadMore = useCallback(async () => {
    const from = sessions?.length ?? 0
    const request = ++latest.current
    const found = await campaigns.listGameSessions(campaignId, tab, from, PAST_PAGE)
    if (request !== latest.current) return
    wanted.current = from + PAST_PAGE
    setTotal(found.total)
    setSessions((shown) => {
      const known = new Set((shown ?? []).map((s) => s.id))
      return [...(shown ?? []), ...found.sessions.filter((s) => !known.has(s.id))]
    })
  }, [campaignId, tab, sessions])

  return { sessions, total, failed, reload: load, loadMore }
}
