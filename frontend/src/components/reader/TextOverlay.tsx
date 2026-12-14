// Renders an invisible but selectable text layer over a rasterized page image.
// Word positions come from the backend /words endpoint (PDF point coordinates).
// Span positions are percentage-based so the overlay works at any rendered size
// without needing JavaScript dimension tracking.
//
// Props:
//   words          — [{x0, y0, x1, y1, text}] in PDF point space
//   naturalWidth   — PDF page width in points
//   naturalHeight  — PDF page height in points
//   highlightQuery — search terms to highlight in gold
//   highlightText  — bookmark text to highlight in teal

import { useMemo } from 'react'
import type { Schema } from '../../api'
import './textOverlay.css'

// The overlay's text is drawn in this font: a generic one, so it is there to
// measure the moment the page shows, without waiting on a web font.
const FONT_FAMILY = 'sans-serif'
const MEASURE_PX = 100
// A font's height (ascent + descent) in ems, for when it can't be measured.
const DEFAULT_EM_HEIGHT = 1.15

let measureCtx: OffscreenCanvasRenderingContext2D | null | undefined

function measurer(): OffscreenCanvasRenderingContext2D | null {
  if (measureCtx === undefined) {
    // OffscreenCanvas measures without putting an element in the page. Where
    // there is none, the defaults below stand in: the text is sized by a
    // typical font height and left unstretched.
    measureCtx =
      typeof OffscreenCanvas === 'function' ? new OffscreenCanvas(1, 1).getContext('2d') : null
    if (measureCtx) measureCtx.font = `${MEASURE_PX}px ${FONT_FAMILY}`
  }
  return measureCtx
}

/** The overlay font's height in ems: how tall a selection of its text is drawn. */
function emHeight(ctx: OffscreenCanvasRenderingContext2D | null): number {
  const m = ctx?.measureText('Hg')
  const h = m ? m.fontBoundingBoxAscent + m.fontBoundingBoxDescent : NaN
  return h > 0 ? h / MEASURE_PX : DEFAULT_EM_HEIGHT
}

/**
 * How much to stretch each word's text sideways so it spans the word's box.
 *
 * The text is sized so its height fills the box, and the box's own aspect is
 * in PDF points, so the stretch is the same at every rendered size: the box's
 * width over the width the text takes at the box's height.
 */
function stretches(
  words: Schema<'PageWord'>[],
  em: number,
  ctx: OffscreenCanvasRenderingContext2D | null
): number[] {
  return words.map((w) => {
    const height = w.y1 - w.y0
    const textWidth = ctx ? (ctx.measureText(w.text).width / MEASURE_PX) * (height / em) : 0
    return textWidth > 0 ? (w.x1 - w.x0) / textWidth : 1
  })
}

interface Props {
  words: Schema<'PageWord'>[]
  naturalWidth: number
  naturalHeight: number
  highlightQuery?: string | null
  highlightText?: string | null
}

function parseTerms(str: string | null | undefined): string[] {
  if (!str) return []
  return str
    .replace(/["*]/g, '')
    .split(/\s+/)
    .filter((t) => t.length >= 2 && !['and', 'or', 'not'].includes(t.toLowerCase()))
}

export default function TextOverlay({
  words,
  naturalWidth,
  naturalHeight,
  highlightQuery,
  highlightText,
}: Props) {
  // The invisible text has to cover each word's box exactly - it is what the
  // browser highlights as a selection - so it is sized to the box's height and
  // stretched to its width. A guessed size left selections short and off to
  // one side of the words on the page.
  const { em, scaleX } = useMemo(() => {
    const ctx = measurer()
    const em = emHeight(ctx)
    return { em, scaleX: stretches(words, em, ctx) }
  }, [words])

  if (!words.length || !naturalWidth) return null

  const searchTerms = parseTerms(highlightQuery)
  const bookmarkTerms = parseTerms(highlightText)

  return (
    // Hidden from screen readers: one absolutely placed span per word reads as
    // a stutter, and the reader gives them the same text as paragraphs
    // (PageTextForScreenReaders). Mouse selection is unaffected.
    <div
      aria-hidden="true"
      style={{
        position: 'absolute',
        inset: 0,
        overflow: 'hidden',
        pointerEvents: 'none',
        containerType: 'size',
      }}
    >
      {words.map((w, i) => {
        const wl = w.text.toLowerCase()
        const isSearch =
          searchTerms.length > 0 && searchTerms.some((t) => wl.includes(t.toLowerCase()))
        const isBookmark =
          bookmarkTerms.length > 0 && bookmarkTerms.some((t) => wl.includes(t.toLowerCase()))
        const boxHeight = ((w.y1 - w.y0) / naturalHeight) * 100
        const bg = isSearch
          ? 'color-mix(in srgb, var(--gold) 40%, transparent)'
          : isBookmark
            ? 'rgba(76,168,154,0.4)'
            : undefined
        return (
          <span
            key={i}
            data-selectable="true"
            className="text-overlay-word"
            style={{
              position: 'absolute',
              left: `${(w.x0 / naturalWidth) * 100}%`,
              top: `${(w.y0 / naturalHeight) * 100}%`,
              width: `${((w.x1 - w.x0) / naturalWidth) * 100}%`,
              height: `${boxHeight}%`,
              // A line exactly the box's height, of text whose ascent and
              // descent together fill it, so a selection covers the box.
              fontSize: `${boxHeight / em}cqh`,
              lineHeight: `${boxHeight}cqh`,
              fontFamily: FONT_FAMILY,
              overflow: 'hidden',
              color: 'transparent',
              backgroundColor: bg,
              borderRadius: bg ? 2 : undefined,
              whiteSpace: 'pre',
              cursor: 'text',
              pointerEvents: 'auto',
              userSelect: 'text',
              WebkitUserSelect: 'text',
            }}
          >
            <span
              style={{
                display: 'inline-block',
                transform: `scaleX(${scaleX[i]})`,
                transformOrigin: '0 0',
              }}
            >
              {/* The space, past the box and clipped, separates the words when
                  a selection is copied. */}
              {w.text}{' '}
            </span>
          </span>
        )
      })}
    </div>
  )
}
