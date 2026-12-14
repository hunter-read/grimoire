import { render } from '@testing-library/react'
import TextOverlay from './TextOverlay'

const WORDS = [
  { x0: 57, y0: 122.4, x1: 74.3, y1: 133.5, text: 'The' },
  { x0: 76.9, y0: 122.4, x1: 119.7, y1: 133.5, text: 'characters' },
]

const words = (container: HTMLElement) =>
  Array.from(container.querySelectorAll<HTMLElement>('[data-selectable]'))

const stretch = (word: HTMLElement) =>
  Number(/scaleX\(([\d.]+)\)/.exec((word.firstElementChild as HTMLElement).style.transform)?.[1])

// A stand-in for a canvas's 2D context: every character is `charWidth` of the
// font size wide, and the font's ascent and descent are 0.9 and 0.3 of it.
function fakeOffscreenCanvas(charWidth: number) {
  return class {
    getContext() {
      let px = 0
      return {
        set font(f: string) {
          px = parseFloat(f)
        },
        measureText: (text: string) => ({
          width: text.length * charWidth * px,
          fontBoundingBoxAscent: 0.9 * px,
          fontBoundingBoxDescent: 0.3 * px,
        }),
      }
    }
  }
}

describe('TextOverlay', () => {
  afterEach(() => {
    vi.unstubAllGlobals()
    vi.resetModules()
  })

  it('renders nothing without words', () => {
    const { container } = render(<TextOverlay words={[]} naturalWidth={612} naturalHeight={792} />)
    expect(container).toBeEmptyDOMElement()
  })

  it('places each word over its box, its text and a separating space inside', () => {
    const { container } = render(
      <TextOverlay words={WORDS} naturalWidth={612} naturalHeight={792} />
    )
    const [the] = words(container)
    expect(parseFloat(the.style.left)).toBeCloseTo((57 / 612) * 100)
    expect(parseFloat(the.style.top)).toBeCloseTo((122.4 / 792) * 100)
    expect(the.textContent).toBe('The ')
    // The line is exactly as tall as the box, so a selection covers it.
    const boxHeight = ((133.5 - 122.4) / 792) * 100
    expect(parseFloat(the.style.lineHeight)).toBeCloseTo(boxHeight)
  })

  it('without a canvas to measure with, leaves the text unstretched', () => {
    const { container } = render(
      <TextOverlay words={WORDS} naturalWidth={612} naturalHeight={792} />
    )
    expect(words(container).map(stretch)).toEqual([1, 1])
  })

  it('sizes the text to fill the box and stretches it to the box width', async () => {
    vi.stubGlobal('OffscreenCanvas', fakeOffscreenCanvas(0.5))
    vi.resetModules()
    const { default: Overlay } = await import('./TextOverlay')
    const { container } = render(<Overlay words={WORDS} naturalWidth={612} naturalHeight={792} />)
    const [the, characters] = words(container)

    // Ascent + descent is 1.2 em, so the font is the box height over 1.2.
    const boxHeight = ((133.5 - 122.4) / 792) * 100
    expect(parseFloat(the.style.fontSize)).toBeCloseTo(boxHeight / 1.2)

    // At that size "The" is 3 * 0.5 * (11.1 / 1.2) points wide; its box 17.3.
    const fontPt = (133.5 - 122.4) / 1.2
    expect(stretch(the)).toBeCloseTo((74.3 - 57) / (3 * 0.5 * fontPt))
    expect(stretch(characters)).toBeCloseTo((119.7 - 76.9) / (10 * 0.5 * fontPt))
  })

  it('marks words matching the search', () => {
    const { container } = render(
      <TextOverlay words={WORDS} naturalWidth={612} naturalHeight={792} highlightQuery="chara" />
    )
    const [the, characters] = words(container)
    expect(the.style.backgroundColor).toBe('')
    expect(characters.style.backgroundColor).not.toBe('')
  })
})
