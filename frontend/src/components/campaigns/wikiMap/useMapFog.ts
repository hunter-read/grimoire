import { useCallback, useEffect, useRef, useState } from 'react'
import { campaigns, type ApiError } from '../../../api'
import {
  cellKey,
  DEFAULT_GRID,
  keyCell,
  type Cell,
  type FogGrid,
  type WikiFog,
} from './fogGeometry'

const keysOf = (fog: WikiFog | null) => new Set((fog?.revealed ?? []).map(cellKey))

/**
 * A map page's fog while a GM works on it (issue #138).
 *
 * A stroke shows at once and is saved when it ends, as the cells it changed.
 * Saves go one after another, and the server's answer is only taken once none
 * is waiting: an earlier one doesn't know of the strokes painted since.
 */
export default function useMapFog(campaignId: string, pageId: string, stored: WikiFog | null) {
  const [fog, setFog] = useState(stored)
  const [revealed, setRevealed] = useState<ReadonlySet<string>>(() => keysOf(stored))
  const [error, setError] = useState<string | null>(null)
  const shown = useRef(revealed)
  const stroke = useRef(new Map<string, boolean>())
  const waiting = useRef(0)
  const queue = useRef<Promise<unknown>>(Promise.resolve())
  const saved = useRef(stored)

  const show = useCallback((cells: ReadonlySet<string>) => {
    shown.current = cells
    setRevealed(cells)
  }, [])
  const take = useCallback(
    (next: WikiFog | null) => {
      saved.current = next
      if (waiting.current || stroke.current.size) return
      setFog(next)
      show(keysOf(next))
    },
    [show]
  )

  useEffect(() => take(stored), [stored, take])

  const send = useCallback(
    (request: () => Promise<WikiFog>) => {
      waiting.current += 1
      const run = queue.current.then(async () => {
        try {
          const next = await request()
          waiting.current -= 1
          setError(null)
          take(next)
          return true
        } catch (e) {
          waiting.current -= 1
          setError((e as ApiError).message)
          take(saved.current)
          return false
        }
      })
      queue.current = run
      return run
    },
    [take]
  )

  /** Show some cells revealed or hidden; `saveStroke` sends them. */
  const paint = useCallback(
    (cells: Cell[], tool: 'reveal' | 'hide') => {
      const reveal = tool === 'reveal'
      const changed = cells.map(cellKey).filter((key) => shown.current.has(key) !== reveal)
      if (!changed.length) return
      const next = new Set(shown.current)
      for (const key of changed) {
        if (reveal) next.add(key)
        else next.delete(key)
        stroke.current.set(key, reveal)
      }
      show(next)
    },
    [show]
  )

  const saveStroke = useCallback(() => {
    if (!stroke.current.size) return
    const changes = [...stroke.current]
    stroke.current = new Map()
    const pick = (wanted: boolean) =>
      changes.filter(([, reveal]) => reveal === wanted).map(([key]) => keyCell(key))
    const grid = fog && {
      shape: fog.shape,
      size: fog.size,
      offset_x: fog.offset_x,
      offset_y: fog.offset_y,
    }
    void send(() =>
      campaigns.paintWikiFog(campaignId, pageId, { reveal: pick(true), hide: pick(false), grid })
    )
  }, [campaignId, pageId, send, fog])

  /** Take back what `paint` has shown since the last stroke was saved. */
  const dropStroke = useCallback(() => {
    const next = new Set(shown.current)
    for (const [key, reveal] of stroke.current) {
      if (reveal) next.delete(key)
      else next.add(key)
    }
    stroke.current = new Map()
    show(next)
    // Unless a save is still to answer: what others did during the stroke.
    take(saved.current)
  }, [show, take])

  /** Turn the fog on or off, or lay another grid. Resolves to whether it was saved. */
  const update = useCallback(
    (changes: { enabled?: boolean } & Partial<FogGrid>) => {
      // Shown at once, and put back by `send` if it can't be saved.
      setFog((now) => ({
        ...(now ?? { ...DEFAULT_GRID, enabled: true, revealed: [] }),
        ...changes,
      }))
      return send(() => campaigns.updateWikiFog(campaignId, pageId, changes))
    },
    [campaignId, pageId, send]
  )

  return { fog, revealed, error, paint, saveStroke, dropStroke, update }
}
