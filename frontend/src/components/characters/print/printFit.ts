import type { PageBox, PrintScale } from './printOptions'

// How a sheet is made to fit the paper.
//
// A sheet is designed for a screen, often a wide one. Laid out at the paper's
// own 700-odd pixels it would fall back to its narrowest arrangement and run to
// a dozen pages, so instead it is laid out wider and scaled down, the way a
// printed character sheet packs a page with small type. `zoom` does the
// scaling: unlike a transform it takes part in layout, so pages still break
// between lines.

/** The class of each part of the sheet that starts on a new page. */
export const PRINT_PAGE_CLASS = 'gc-print-page'

/** What is made of rows, which breaks between them rather than moving whole. */
const ROWS = '.gc-content-list, .gc-list, .gc-list > div, table, tbody'

/** An element that is not to be split across two pages; styled in sheetPrint.css. */
const KEEP = 'data-print-keep'

const FIXED_ZOOM: Record<Exclude<PrintScale, 'fit'>, number> = {
  small: 0.6,
  medium: 0.75,
  large: 1,
}

// From full size down to about 5.5pt, the small print of a published sheet.
const FIT_ZOOMS = [1, 0.95, 0.9, 0.85, 0.8, 0.75, 0.7, 0.65, 0.6, 0.55]

export interface Measured {
  zoom: number
  /** The height of each part that starts a page, unscaled. */
  heights: number[]
  /** Whether something sticks out past the sheet's right edge. */
  overflows: boolean
}

// Of a page that isn't a part's last, how much is filled: a box that doesn't
// fit in what is left of one moves to the next whole.
const FILLED = 0.9

/** How many pages the measured parts take, near enough. */
export function pageCount({ heights, zoom }: Measured, pageHeight: number): number {
  return heights.reduce((total, height) => {
    const pages = (height * zoom) / pageHeight
    return total + (pages <= 1 ? 1 : Math.ceil(pages / FILLED))
  }, 0)
}

/**
 * The zoom that takes the fewest pages without shrinking the type for little
 * gain: saving one page of two is worth small text, one page of ten is not.
 */
export function bestZoom(candidates: Measured[], pageHeight: number): number {
  const fitting = candidates.filter((candidate) => !candidate.overflows)
  // Nothing fits across: the smallest cuts off least.
  if (!fitting.length) return Math.min(...candidates.map((candidate) => candidate.zoom))
  const cost = (candidate: Measured) =>
    pageCount(candidate, pageHeight) * (1 + 0.6 * (1 - candidate.zoom))
  return fitting.reduce((best, next) => (cost(next) < cost(best) ? next : best)).zoom
}

function measure(sheet: HTMLElement, zoom: number, page: PageBox): Measured {
  sheet.style.width = `${Math.floor(page.width / zoom)}px`
  const top = sheet.getBoundingClientRect().top
  // The first part starts with whatever the sheet draws above its pages.
  const starts = Array.from(sheet.querySelectorAll(`.${PRINT_PAGE_CLASS}`))
    .slice(1)
    .map((part) => part.getBoundingClientRect().top - top)
  const edges = [0, ...starts, sheet.offsetHeight]
  return {
    zoom,
    heights: edges.slice(1).map((edge, index) => edge - edges[index]),
    overflows: sheet.scrollWidth > sheet.clientWidth + 1,
  }
}

/**
 * Marks what should stay in one piece: the largest boxes that are still small
 * beside a page. A sheet's own boxes can't be known by name, so they are found
 * by size - a panel of stats moves to the next page whole, while a long list
 * breaks between its rows.
 */
function keepTogether(sheet: HTMLElement, limit: number) {
  sheet.querySelectorAll(`[${KEEP}]`).forEach((element) => element.removeAttribute(KEEP))
  const keep: Element[] = []
  const visit = (parent: Element) => {
    for (const child of Array.from(parent.children)) {
      const height = child instanceof HTMLElement ? child.offsetHeight : 0
      if (height > 0 && height <= limit && !child.matches(ROWS)) keep.push(child)
      else visit(child)
    }
  }
  visit(sheet)
  keep.forEach((element) => element.setAttribute(KEEP, ''))
}

/**
 * Lays the sheet out for the page: sets its width and zoom, and marks the
 * boxes to keep whole. Returns the zoom it settled on.
 *
 * The paper around it is measured at full size, as it prints: scaled down to a
 * small window its lines round differently, and the same sheet would come out
 * smaller from a phone than from a desktop.
 */
export function fitSheet(sheet: HTMLElement, page: PageBox, scale: PrintScale): number {
  const paper = sheet.parentElement
  const previewZoom = paper?.style.zoom || ''
  if (paper) paper.style.zoom = '1'
  sheet.style.zoom = '1'
  const zoom =
    scale === 'fit'
      ? bestZoom(
          FIT_ZOOMS.map((candidate) => measure(sheet, candidate, page)),
          page.height
        )
      : FIXED_ZOOM[scale]
  sheet.style.width = `${Math.floor(page.width / zoom)}px`
  keepTogether(sheet, (page.height / zoom) * 0.4)
  sheet.style.zoom = String(zoom)
  if (paper) paper.style.zoom = previewZoom
  return zoom
}
