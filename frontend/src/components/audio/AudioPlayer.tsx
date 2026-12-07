import type { MouseEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { LuPlay, LuPause, LuListPlus, LuListCheck } from 'react-icons/lu'
import { useAudioPlayer, type AudioTrack } from '../../context/AudioPlayerContext'
import AudioProgressRing from './AudioProgressRing'

/**
 * A thin controller for the global audio player. Given a `track`
 * ({ id, title?, artwork? }), the overlay button plays/pauses that track in the
 * single app-wide player; the optional "Play Next" button queues it after the
 * current track without interrupting playback.
 *
 * A track already in the queue shows a checked icon and the button becomes a
 * no-op rather than disappearing, so the control doesn't shift position on
 * click and queueing the same track twice isn't possible by accident. This
 * mirrors AddToSoundboardButton, so both destinations read the same way.
 *
 * This replaces the old self-contained <audio> element — there is now exactly
 * one audio element app-wide (see GlobalAudioPlayer), so playback survives
 * navigation and multiple controls stay in sync.
 */
export interface AudioPlayerProps {
  track?: AudioTrack | null
  showPlayNext?: boolean
  size?: number
}

export default function AudioPlayer({ track, showPlayNext = false, size = 44 }: AudioPlayerProps) {
  const { t } = useTranslation()
  const { playQueue, playNext, togglePlay, isCurrent, isPlayingId, inQueue } = useAudioPlayer()

  if (!track || !track.id) return null

  const playing = isPlayingId(track.id)
  const current = isCurrent(track.id)

  // Progress ring around the button, so a glance at the control also says how
  // far into the track you are. Only the current track has meaningful progress,
  // so only its control draws (and re-renders for) the ring.
  const ringWidth = Math.max(2, Math.round(size * 0.07))

  const onToggle = (e: MouseEvent) => {
    e.stopPropagation()
    if (isCurrent(track.id)) {
      togglePlay()
    } else {
      playQueue([track])
    }
  }

  // Named with the track: a gallery has a play button on every card, and a row
  // of "Play" buttons tells a screen reader user nothing.
  const title = track.title || t('audio.player.untitled')
  const queued = inQueue(track.id)
  const queueLabel = queued
    ? t('a11y.audio.queued', { title })
    : t('a11y.audio.playNext', { title })

  const onPlayNext = (e: MouseEvent) => {
    e.stopPropagation()
    if (!queued) playNext(track)
  }

  return (
    <>
      <div
        // The ring is a conic-gradient disc masked by the button sitting on top
        // of it, which avoids an SVG and scales with `size`.
        style={{
          position: 'relative',
          width: size,
          height: size,
          borderRadius: '50%',
          flexShrink: 0,
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'center',
        }}
      >
        {/* Always in the same slot, so the button keeps its focus when a click
            makes its track the current one. */}
        {current && <AudioProgressRing />}
        <button
          type="button"
          onClick={onToggle}
          aria-label={t(playing ? 'a11y.audio.pauseTrack' : 'a11y.audio.playTrack', { title })}
          style={{
            // Positioned, so it paints over the absolutely positioned ring.
            position: 'relative',
            width: current ? size - ringWidth * 2 : size,
            height: current ? size - ringWidth * 2 : size,
            borderRadius: '50%',
            border: 'none',
            background: 'var(--overlay)',
            color: 'var(--on-media)',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            cursor: 'pointer',
            boxShadow: '0 2px 8px var(--shadow)',
            flexShrink: 0,
            padding: 0,
          }}
        >
          {playing ? (
            <LuPause size={size * 0.45} />
          ) : (
            <LuPlay size={size * 0.45} style={{ marginLeft: 2 }} />
          )}
        </button>
      </div>
      {showPlayNext && (
        <button
          type="button"
          onClick={onPlayNext}
          aria-label={queueLabel}
          title={queued ? t('audio.player.queued') : t('audio.player.playNext')}
          // Already queued, the button does nothing - said as unavailable rather
          // than as a pressed toggle that cannot be released.
          aria-disabled={queued || undefined}
          style={{
            display: 'inline-flex',
            alignItems: 'center',
            justifyContent: 'center',
            width: 30,
            height: 30,
            borderRadius: '50%',
            border: '1px solid var(--border)',
            background: 'var(--bg-card)',
            color: queued ? 'var(--gold)' : 'var(--text-dim)',
            cursor: queued ? 'default' : 'pointer',
            flexShrink: 0,
          }}
        >
          {queued ? <LuListCheck size={15} /> : <LuListPlus size={15} />}
        </button>
      )}
    </>
  )
}
