import { createContext, useContext } from 'react'

/** Where the global player is in the current track, in seconds. */
export interface AudioPosition {
  currentTime: number
  /** 0 until the track's metadata has loaded (or for a stream). */
  duration: number
}

/**
 * The playback position, kept apart from AudioPlayerContext on purpose: the
 * <audio> element's `timeupdate` fires several times a second, and anything
 * reading the position re-renders that often. Only the player UI (the docked
 * bar and a playing track's progress ring) reads it, so the app shell and the
 * routed views stay still during playback. AudioPlayerProvider provides it.
 */
export const AudioPositionContext = createContext<AudioPosition | null>(null)

const NO_POSITION: AudioPosition = { currentTime: 0, duration: 0 }

export function useAudioPosition(): AudioPosition {
  // Outside the provider (isolated component tests) nothing is playing.
  return useContext(AudioPositionContext) ?? NO_POSITION
}
