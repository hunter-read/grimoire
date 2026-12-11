/**
 * True for a filename the browser plays as video: an animated map or token
 * (.webm/.mp4). Mirrors the backend's MAP_VIDEO_EXTS and TOKEN_VIDEO_EXTS.
 */
export function isVideoFilename(name: string | null | undefined): boolean {
  return /\.(webm|mp4)$/i.test(name || '')
}
