// What the player picks in the print view, and the paper it comes to.

export const PAPER_SIZES = {
  a4: { label: 'A4', width: 210, height: 297 },
  a5: { label: 'A5', width: 148, height: 210 },
  letter: { label: 'Letter', width: 215.9, height: 279.4 },
  legal: { label: 'Legal', width: 215.9, height: 355.6 },
} as const

export type PaperSize = keyof typeof PAPER_SIZES
export type Orientation = 'portrait' | 'landscape'
/** How large the sheet is drawn; `fit` picks for the fewest legible pages. */
export type PrintScale = 'fit' | 'small' | 'medium' | 'large'

export const PRINT_SCALES: PrintScale[] = ['fit', 'small', 'medium', 'large']

export interface PrintOptions {
  paper: PaperSize
  orientation: Orientation
  scale: PrintScale
  /** Whether the full text of picked entries follows the sheet. */
  entries: boolean
}

const STORAGE_KEY = 'grimoire-sheet-print'

/** The paper's margin, in mm. Printers can't reach the last few of them. */
export const MARGIN = 10

// Where the shops sell Letter; everywhere else it is A4.
const LETTER_REGIONS = new Set(['US', 'CA', 'MX', 'PH', 'CL', 'CO', 'VE', 'CR', 'GT', 'PA', 'DO'])

function defaultPaper(): PaperSize {
  const region = /-([A-Z]{2})\b/.exec(navigator.language || '')?.[1]
  return region && LETTER_REGIONS.has(region) ? 'letter' : 'a4'
}

/** The options picked last time in this browser, or sensible ones. */
export function loadPrintOptions(): PrintOptions {
  let saved: Partial<PrintOptions> = {}
  try {
    const parsed: unknown = JSON.parse(localStorage.getItem(STORAGE_KEY) || '{}')
    if (parsed && typeof parsed === 'object') saved = parsed
  } catch {
    // Storage is off, or holds something else: the defaults will do.
  }
  return {
    paper:
      typeof saved.paper === 'string' && Object.hasOwn(PAPER_SIZES, saved.paper)
        ? saved.paper
        : defaultPaper(),
    orientation: saved.orientation === 'landscape' ? 'landscape' : 'portrait',
    scale: saved.scale && PRINT_SCALES.includes(saved.scale) ? saved.scale : 'fit',
    entries: saved.entries === true,
  }
}

export function savePrintOptions(options: PrintOptions): void {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(options))
  } catch {
    // Remembering is a convenience; printing works without it.
  }
}

export interface PageBox {
  /** The whole sheet of paper, in mm. */
  paperWidth: number
  paperHeight: number
  /** The part inside the margins, in CSS pixels. */
  width: number
  height: number
}

const PX_PER_MM = 96 / 25.4

export function pageBox({ paper, orientation }: PrintOptions): PageBox {
  const { width: short, height: long } = PAPER_SIZES[paper]
  const [paperWidth, paperHeight] = orientation === 'landscape' ? [long, short] : [short, long]
  // Rounded down: a pixel too wide and the browser shrinks the whole page.
  const inside = (mm: number) => Math.floor((mm - 2 * MARGIN) * PX_PER_MM)
  return { paperWidth, paperHeight, width: inside(paperWidth), height: inside(paperHeight) }
}

// Text for a CSS string: quoted, with everything that could end it escaped.
function cssString(text: string): string {
  const safe = text.replace(
    /[^\p{L}\p{N} .,!?&()'·-]/gu,
    (char) => `\\${char.codePointAt(0)!.toString(16)} `
  )
  return `"${safe}"`
}

/**
 * The `@page` rule for these options. The character's name and the page number
 * go in the bottom margin, so loose sheets can be put back together; a browser
 * without margin boxes leaves them out.
 */
export function pageRule(options: PrintOptions, name: string): string {
  const { paperWidth, paperHeight } = pageBox(options)
  const small = 'font: 8pt sans-serif; color: #555;'
  return `@page {
  size: ${paperWidth}mm ${paperHeight}mm;
  margin: ${MARGIN}mm;
  @bottom-left { content: ${cssString(name)}; ${small} }
  @bottom-right { content: counter(page) " / " counter(pages); ${small} }
}`
}
