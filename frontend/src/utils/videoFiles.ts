/**
 * True for a filename the browser plays as video: an animated map (.webm/.mp4)
 * or an animated token (.webm). Mirrors the backend's MAP_VIDEO_EXTS, which
 * holds TOKEN_VIDEO_EXTS.
 */
export function isVideoFilename(name: string | null | undefined): boolean {
  return /\.(webm|mp4)$/i.test(name || '')
}
