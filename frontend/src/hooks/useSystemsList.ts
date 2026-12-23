import { useCallback, useEffect, useRef, useState } from 'react'
import api from '../api'
import { useAuth } from '../context/AuthContext'
import type { GameType } from '../utils/armory'
import { fillSystemRows, type SystemRow } from '../utils/systemRows'
import { forgetSystems, keepSystems, keptSystems } from '../utils/systemsListCache'
import { LIBRARY_CHANGED } from './useFileActions'
import useLibraryChanged from './useLibraryChanged'
import useLiveUpdates from './useLiveUpdates'

// How much of each description the grid asks for: enough to fill the three
// lines a card shows at its widest (a one-column grid just under 460px, some
// 70 characters a line).
const CARD_DESCRIPTION_CHARS = 280

/**
 * Coming back to the tab loads the list again only once it is this old. It is
 * too large to fetch at every return for the odd scan that ended meanwhile.
 */
export const LIST_AGE_MS = 10 * 60_000

// For the module's life, not the hook's: files are moved and deleted from pages
// where no list is on screen to hear about it.
window.addEventListener(LIBRARY_CHANGED, forgetSystems)

export interface SystemsList {
  /** Null until there is something to show. */
  systems: SystemRow[] | null
  /** Patch the list after a save, so the grid follows without a refetch. */
  setSystems: (update: (prev: SystemRow[] | null) => SystemRow[] | null) => void
  /** The last load failed. The list may still hold what was there before. */
  failed: boolean
  retry: () => void
}

/**
 * Every system of one game type, for the Library and the Armory.
 *
 * The list is a large response, and a reader goes back to it from every system
 * they open. So the last one is kept in memory: a return shows it straight
 * away, and the fresh one replaces it when it arrives.
 */
export default function useSystemsList(gameType: GameType): SystemsList {
  const user = useAuth()?.user
  // What the server's answer depends on. A change of any of these must not
  // show the old list, even for the moment before the new one arrives.
  const owner = JSON.stringify([
    user?.id,
    user?.role,
    user && 'allow_explicit' in user ? user.allow_explicit : null,
  ])
  const key = `${gameType} ${owner}`
  // Starts from the kept list, so what is on screen stays there if that list is
  // dropped (files changed) before the fresh one arrives.
  const [shown, setShown] = useState<{ key: string; rows: SystemRow[] } | null>(() => {
    const rows = keptSystems(gameType, owner)
    return rows && { key, rows }
  })
  const [failed, setFailed] = useState(false)
  const [attempt, setAttempt] = useState(0)
  const systems = shown?.key === key ? shown.rows : keptSystems(gameType, owner)

  // The rows a patch starts from, and how many patches there have been.
  const latest = useRef(systems)
  latest.current = systems
  const patches = useRef(0)
  const askedAt = useRef(0)

  const show = useCallback(
    (rows: SystemRow[]) => {
      latest.current = rows
      keepSystems(gameType, owner, rows)
      setShown({ key: `${gameType} ${owner}`, rows })
    },
    [gameType, owner]
  )

  // Children are fetched up front so the group toggle can flatten containers
  // without a second round trip; the grouped view filters them back out.
  useEffect(() => {
    let current = true
    setFailed(false)
    const load = () => {
      const before = patches.current
      askedAt.current = Date.now()
      api
        .get(
          `/systems?include_children=true&game_type=${gameType}&description_chars=${CARD_DESCRIPTION_CHARS}&fields=card`
        )
        .then((rows) => {
          if (!current) return
          // Edited while this was on its way, so it may predate the edit.
          if (patches.current !== before) load()
          else show(fillSystemRows(rows))
        })
        .catch(() => {
          if (current) setFailed(true)
        })
    }
    load()
    return () => {
      current = false
    }
  }, [attempt, gameType, show])

  const retry = useCallback(() => setAttempt((n) => n + 1), [])
  useLibraryChanged(retry)
  // A scan found something: the fresh list replaces this one when it arrives.
  useLiveUpdates((event) => event.type === 'library.updated', retry, {
    afterGap: () => Date.now() - askedAt.current >= LIST_AGE_MS,
  })

  const setSystems = useCallback<SystemsList['setSystems']>(
    (update) => {
      const next = update(latest.current)
      if (!next) return
      patches.current += 1
      show(next)
    },
    [show]
  )

  return { systems, setSystems, failed, retry }
}
