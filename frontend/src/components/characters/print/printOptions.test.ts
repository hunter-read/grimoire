import { describe, it, expect, afterEach, vi } from 'vitest'
import { loadPrintOptions, pageBox, pageRule, savePrintOptions } from './printOptions'
import type { PrintOptions } from './printOptions'

const KEY = 'grimoire-sheet-print'
const options: PrintOptions = {
  paper: 'a4',
  orientation: 'portrait',
  scale: 'fit',
  entries: false,
}

afterEach(() => {
  localStorage.clear()
  vi.restoreAllMocks()
})

describe('loadPrintOptions', () => {
  it('starts on the paper the reader’s region uses', () => {
    vi.spyOn(navigator, 'language', 'get').mockReturnValue('en-US')
    expect(loadPrintOptions()).toEqual({ ...options, paper: 'letter' })
    vi.spyOn(navigator, 'language', 'get').mockReturnValue('de-DE')
    expect(loadPrintOptions()).toEqual(options)
    vi.spyOn(navigator, 'language', 'get').mockReturnValue('fr')
    expect(loadPrintOptions().paper).toBe('a4')
  })

  it('comes back as it was left', () => {
    const picked: PrintOptions = {
      paper: 'legal',
      orientation: 'landscape',
      scale: 'large',
      entries: true,
    }
    savePrintOptions(picked)
    expect(loadPrintOptions()).toEqual(picked)
  })

  it('falls back on the defaults for anything it does not know', () => {
    vi.spyOn(navigator, 'language', 'get').mockReturnValue('de-DE')
    localStorage.setItem(KEY, JSON.stringify({ paper: 'toString', orientation: 'up', scale: 9 }))
    expect(loadPrintOptions()).toEqual(options)
    for (const stored of ['not json', 'null', '3']) {
      localStorage.setItem(KEY, stored)
      expect(loadPrintOptions()).toEqual(options)
    }
  })

  it('works without storage', () => {
    vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {
      throw new Error('blocked')
    })
    expect(() => savePrintOptions(options)).not.toThrow()
  })
})

describe('the page', () => {
  it('is turned on its side for landscape', () => {
    const upright = pageBox(options)
    const sideways = pageBox({ ...options, orientation: 'landscape' })
    expect(upright).toEqual({ paperWidth: 210, paperHeight: 297, width: 718, height: 1046 })
    expect(sideways.width).toBe(upright.height)
    expect(sideways.height).toBe(upright.width)
  })

  it('is what the browser is told to print on', () => {
    const rule = pageRule({ ...options, orientation: 'landscape' }, 'Aldric')
    expect(rule).toContain('size: 297mm 210mm')
    expect(rule).toContain('content: "Aldric"')
  })

  it('keeps a name inside its string', () => {
    const rule = pageRule(options, 'Æl "x"; } * { display: none')
    expect(rule).toContain('content: "Æl \\22 x\\22 \\3b  \\7d  \\2a  \\7b  display\\3a  none"')
  })
})
