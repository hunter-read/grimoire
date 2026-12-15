import type { CSSProperties } from 'react'

/**
 * Keeps words whole when a table sizes its columns to their text.
 *
 * `body` sets the legacy `word-break: break-word`, which lets a word break at
 * any letter when the browser works out how narrow a column may go. An
 * auto-width table then squeezes a short column down to a letter or three a
 * line ("Con / diti / on") to give the long one more room. `normal` keeps
 * whole words in that sum; the `overflow-wrap: break-word` a table inherits
 * from `body` still breaks a word too long to fit, and a table wider than its
 * panel scrolls sideways in its wrapper.
 */
export const TABLE_WHOLE_WORDS: CSSProperties = { wordBreak: 'normal' }
