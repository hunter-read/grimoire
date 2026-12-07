import {
  createContext,
  useContext,
  useRef,
  useState,
  useCallback,
  useEffect,
  useMemo,
  type Dispatch,
  type ReactNode,
  type RefObject,
  type SetStateAction,
} from 'react'
import api, { type Schema } from '../api'
import useSessionState from '../hooks/useSessionState'
import { AudioPositionContext, type AudioPosition } from './AudioPositionContext'

/** A queue entry: only `id` is required; the rest is display metadata. */
export interface AudioTrack {
  id: string
  title?: string
  artist?: string
  artwork?: boolean
  /** Set once a lazy GET /audio/:id has resolved (or failed) for this entry. */
  _hydrated?: boolean
}

export interface AudioPlayerContextValue {
  audioRef: RefObject<HTMLAudioElement | null>
  playRequested: RefObject<boolean>
  queue: AudioTrack[]
  currentIndex: number
  currentTrack: AudioTrack | null
  isPlaying: boolean
  setIsPlaying: Dispatch<SetStateAction<boolean>>
  // The position itself (currentTime, duration) is read with useAudioPosition()
  // from AudioPositionContext, so its several-a-second updates reach only the
  // player UI. Only the <audio> element's handlers write it.
  setCurrentTime: Dispatch<SetStateAction<number>>
  setDuration: Dispatch<SetStateAction<number>>
  repeatOne: boolean
  expanded: boolean
  // actions
  playQueue: (tracks: AudioTrack[] | null | undefined, startIndex?: number) => void
  playNext: (track: AudioTrack | null | undefined) => void
  addToQueue: (track: AudioTrack | null | undefined) => void
  next: () => void
  prev: () => void
  togglePlay: () => void
  toggleRepeat: () => void
  seek: (t: number) => void
  removeAt: (index: number) => void
  jumpTo: (index: number) => void
  moveTrack: (from: number, to: number) => void
  clear: () => void
  toggleExpanded: () => void
  // selectors
  isCurrent: (id: string) => boolean
  isPlayingId: (id: string) => boolean
  inQueue: (id: string) => boolean
}

const AudioPlayerContext = createContext<AudioPlayerContextValue | null>(null)

// A track ref is the minimal shape we need to play + display a queue entry:
//   { id, title?, artist?, artwork? }
// The audio file URL is derived from `id` at play time, so only the id is
// required. Entries added with just an id (campaign resources, note embeds) are
// lazily hydrated from GET /audio/:id so the player/queue show a rich label.

// A track needs hydrating only if it has an id but no display title yet and we
// haven't already resolved (or failed) a fetch for it. Tracks added with a
// title/artist (gallery, detail view) are already rich and never fetched.
const needsHydration = (t: AudioTrack | null | undefined) => t && t.id && !t.title && !t._hydrated

/**
 * Owns the single app-wide <audio> element (via `audioRef`, attached by
 * GlobalAudioPlayer) and the playback queue. Every play button in the app is a
 * thin controller that calls these actions instead of owning its own audio.
 *
 * Queue, current index, and repeat mode persist across in-session navigation
 * (sessionStorage) and reset on a hard refresh. Playback state (isPlaying,
 * currentTime) is ephemeral and driven by the <audio> element's events.
 *
 * The context value is memoised and its actions are stable, so a consumer only
 * re-renders when the queue or the playing state changes - not on every
 * `timeupdate`, whose position goes to AudioPositionContext instead.
 */
export function AudioPlayerProvider({ children }: { children?: ReactNode }) {
  const audioRef = useRef<HTMLAudioElement | null>(null)

  const [queue, setQueue] = useSessionState<AudioTrack[]>('grimoire:audio:queue', [])
  const [currentIndex, setCurrentIndex] = useSessionState('grimoire:audio:index', -1)
  const [repeatOne, setRepeatOne] = useSessionState('grimoire:audio:repeatOne', false)

  const [isPlaying, setIsPlaying] = useState(false)
  const [currentTime, setCurrentTime] = useState(0)
  const [duration, setDuration] = useState(0)
  const [expanded, setExpanded] = useState(false)

  const currentTrack = currentIndex >= 0 ? queue[currentIndex] : null

  // When the current track changes, the GlobalAudioPlayer reloads the <audio>
  // src; we (re)start playback for any index >= 0. A request flag tells the
  // player to call play() once the new src is ready.
  const playRequested = useRef(false)

  const playQueue = useCallback(
    (tracks: AudioTrack[] | null | undefined, startIndex = 0) => {
      const list = (tracks || []).filter((t) => t && t.id)
      if (list.length === 0) return
      const idx = Math.min(Math.max(startIndex, 0), list.length - 1)
      setQueue(list)
      setCurrentIndex(idx)
      playRequested.current = true
      setExpanded(false)
    },
    [setQueue, setCurrentIndex]
  )

  const playNext = useCallback(
    (track: AudioTrack | null | undefined) => {
      if (!track || !track.id) return
      setQueue((prev) => {
        if (prev.length === 0) {
          // Nothing playing — start this track immediately.
          setCurrentIndex(0)
          playRequested.current = true
          return [track]
        }
        const next = [...prev]
        next.splice(currentIndex + 1, 0, track)
        return next
      })
    },
    [currentIndex, setQueue, setCurrentIndex]
  )

  const addToQueue = useCallback(
    (track: AudioTrack | null | undefined) => {
      if (!track || !track.id) return
      setQueue((prev) => {
        if (prev.length === 0) {
          setCurrentIndex(0)
          playRequested.current = true
          return [track]
        }
        return [...prev, track]
      })
    },
    [setQueue, setCurrentIndex]
  )

  const next = useCallback(() => {
    setCurrentIndex((i) => {
      if (i < queue.length - 1) {
        playRequested.current = true
        return i + 1
      }
      // End of queue — stop.
      playRequested.current = false
      const el = audioRef.current
      if (el) el.pause()
      setIsPlaying(false)
      return i
    })
  }, [queue.length, setCurrentIndex])

  const prev = useCallback(() => {
    const el = audioRef.current
    // If we're more than ~3s into the track, restart it instead of going back.
    if (el && el.currentTime > 3) {
      el.currentTime = 0
      return
    }
    setCurrentIndex((i) => {
      if (i > 0) {
        playRequested.current = true
        return i - 1
      }
      return i
    })
  }, [setCurrentIndex])

  const togglePlay = useCallback(() => {
    const el = audioRef.current
    if (!el || currentIndex < 0) return
    if (el.paused) {
      el.play().catch(() => {})
    } else {
      el.pause()
    }
  }, [currentIndex])

  const toggleRepeat = useCallback(() => setRepeatOne((r) => !r), [setRepeatOne])

  const seek = useCallback((t: number) => {
    const el = audioRef.current
    if (el && Number.isFinite(t)) el.currentTime = t
  }, [])

  const removeAt = useCallback(
    (index: number) => {
      setQueue((prev) => {
        const nextQueue = prev.filter((_, i) => i !== index)
        setCurrentIndex((ci) => {
          if (nextQueue.length === 0) return -1
          if (index < ci) return ci - 1
          if (index === ci) {
            // Removed the current track: keep the same slot (now the next track),
            // clamped to the new bounds, and request playback of it.
            playRequested.current = true
            return Math.min(ci, nextQueue.length - 1)
          }
          return ci
        })
        return nextQueue
      })
    },
    [setQueue, setCurrentIndex]
  )

  const jumpTo = useCallback(
    (index: number) => {
      if (index < 0 || index >= queue.length) return
      playRequested.current = true
      setCurrentIndex(index)
    },
    [queue.length, setCurrentIndex]
  )

  // Reorder the queue by moving the track at `from` to `to`, keeping the
  // currently-playing track selected (no remove/re-add, so playback continues).
  const moveTrack = useCallback(
    (from: number, to: number) => {
      setQueue((prev) => {
        if (from === to || from < 0 || to < 0 || from >= prev.length || to >= prev.length)
          return prev
        const next = [...prev]
        const [moved] = next.splice(from, 1)
        next.splice(to, 0, moved)
        // Keep currentIndex pointing at the same (still-playing) track.
        setCurrentIndex((ci) => {
          if (ci === from) return to
          // A track moved across the current slot shifts it by one.
          if (from < ci && to >= ci) return ci - 1
          if (from > ci && to <= ci) return ci + 1
          return ci
        })
        return next
      })
    },
    [setQueue, setCurrentIndex]
  )

  const clear = useCallback(() => {
    const el = audioRef.current
    if (el) el.pause()
    setQueue([])
    setCurrentIndex(-1)
    setIsPlaying(false)
    setExpanded(false)
  }, [setQueue, setCurrentIndex])

  const toggleExpanded = useCallback(() => setExpanded((e) => !e), [])

  // Whether a track is anywhere in the queue — what the "Play next" control
  // uses to show an already-queued state, mirroring the soundboard's pad check.
  const inQueue = useCallback((id: string) => queue.some((t) => t.id === id), [queue])

  const isCurrent = useCallback((id: string) => currentTrack?.id === id, [currentTrack])
  const isPlayingId = useCallback(
    (id: string) => isPlaying && currentTrack?.id === id,
    [isPlaying, currentTrack]
  )

  // If the persisted index points past the end of a (restored) queue, reset it.
  useEffect(() => {
    if (currentIndex >= queue.length) setCurrentIndex(queue.length - 1)
  }, [queue.length, currentIndex, setCurrentIndex])

  // Lazily hydrate queue entries that were added with only an id (campaign
  // resources, note embeds) so the player/queue show title + artwork. Each id is
  // fetched at most once; results patch every matching entry still in the queue.
  const hydratingIds = useRef(new Set<string>())
  useEffect(() => {
    const pending = queue.filter((t) => needsHydration(t) && !hydratingIds.current.has(t.id))
    if (pending.length === 0) return
    const ids = [...new Set(pending.map((t) => t.id))]
    ids.forEach((id) => hydratingIds.current.add(id))
    ids.forEach((id) => {
      api
        .get(`/audio/${id}`)
        .then((raw) => {
          const data = raw as Schema<'AudioDetailResponse'>
          setQueue((prev) =>
            prev.map((t) =>
              t.id === id
                ? {
                    ...t,
                    title: t.title || data.title || data.filename,
                    artist: t.artist || data.artist || '',
                    artwork: t.artwork || !!data.has_artwork,
                    _hydrated: true,
                  }
                : t
            )
          )
        })
        .catch(() => {
          // Mark resolved-with-no-metadata so we don't keep retrying a bad id.
          setQueue((prev) => prev.map((t) => (t.id === id ? { ...t, _hydrated: true } : t)))
        })
        .finally(() => {
          hydratingIds.current.delete(id)
        })
    })
  }, [queue, setQueue])

  const value = useMemo<AudioPlayerContextValue>(
    () => ({
      audioRef,
      playRequested,
      queue,
      currentIndex,
      currentTrack,
      isPlaying,
      setIsPlaying,
      setCurrentTime,
      setDuration,
      repeatOne,
      expanded,
      // actions
      playQueue,
      playNext,
      addToQueue,
      next,
      prev,
      togglePlay,
      toggleRepeat,
      seek,
      removeAt,
      jumpTo,
      moveTrack,
      clear,
      toggleExpanded,
      // selectors
      isCurrent,
      isPlayingId,
      inQueue,
    }),
    [
      queue,
      currentIndex,
      currentTrack,
      isPlaying,
      repeatOne,
      expanded,
      playQueue,
      playNext,
      addToQueue,
      next,
      prev,
      togglePlay,
      toggleRepeat,
      seek,
      removeAt,
      jumpTo,
      moveTrack,
      clear,
      toggleExpanded,
      isCurrent,
      isPlayingId,
      inQueue,
    ]
  )

  const position = useMemo<AudioPosition>(
    () => ({ currentTime, duration }),
    [currentTime, duration]
  )

  return (
    <AudioPlayerContext.Provider value={value}>
      <AudioPositionContext.Provider value={position}>{children}</AudioPositionContext.Provider>
    </AudioPlayerContext.Provider>
  )
}

export function useAudioPlayer(): AudioPlayerContextValue {
  const ctx = useContext(AudioPlayerContext)
  if (!ctx) {
    // A no-op fallback keeps controllers safe to render outside the provider
    // (e.g. in isolated component tests that don't wrap with the provider).
    return NOOP_PLAYER
  }
  return ctx
}

const NOOP = () => {}
const NOOP_PLAYER: AudioPlayerContextValue = {
  audioRef: { current: null },
  playRequested: { current: false },
  queue: [],
  currentIndex: -1,
  currentTrack: null,
  isPlaying: false,
  setIsPlaying: NOOP,
  setCurrentTime: NOOP,
  setDuration: NOOP,
  repeatOne: false,
  expanded: false,
  playQueue: NOOP,
  playNext: NOOP,
  addToQueue: NOOP,
  next: NOOP,
  prev: NOOP,
  togglePlay: NOOP,
  toggleRepeat: NOOP,
  seek: NOOP,
  removeAt: NOOP,
  jumpTo: NOOP,
  moveTrack: NOOP,
  clear: NOOP,
  toggleExpanded: NOOP,
  isCurrent: () => false,
  isPlayingId: () => false,
  inQueue: () => false,
}
