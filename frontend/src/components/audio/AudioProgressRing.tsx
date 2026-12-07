import { useAudioPosition } from '../../context/AudioPositionContext'

/**
 * The progress ring behind a playing track's play button: a conic-gradient
 * disc filling its (relatively positioned) parent, which the button sits on
 * top of. Its own component so only the current track's control reads the
 * playback position and re-renders on every timeupdate - not every play button
 * in a gallery.
 */
export default function AudioProgressRing() {
  const { currentTime, duration } = useAudioPosition()
  // A zero/unknown duration (still loading, or a stream) leaves the ring empty.
  const progress = duration > 0 ? Math.min(Math.max(currentTime / duration, 0), 1) : 0
  return (
    <div
      data-testid="audio-progress-ring"
      aria-hidden="true"
      style={{
        position: 'absolute',
        inset: 0,
        borderRadius: '50%',
        background: `conic-gradient(var(--gold) ${progress * 360}deg, var(--border) 0deg)`,
      }}
    />
  )
}
