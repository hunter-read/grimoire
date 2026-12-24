import { describe, it, expect, afterEach, vi } from 'vitest'
import { bestZoom, fitSheet, pageCount } from './printFit'
import type { PageBox } from './printOptions'

const page: PageBox = { paperWidth: 210, paperHeight: 297, width: 700, height: 1000 }

describe('pageCount', () => {
  it('counts each part of the sheet from a page of its own', () => {
    expect(pageCount({ zoom: 1, heights: [400, 300], overflows: false }, 1000)).toBe(2)
    expect(pageCount({ zoom: 0.5, heights: [1900], overflows: false }, 1000)).toBe(1)
  })

  it('allows for the room lost where a box moves to the next page whole', () => {
    expect(pageCount({ zoom: 1, heights: [1950], overflows: false }, 1000)).toBe(3)
    expect(pageCount({ zoom: 1, heights: [1700], overflows: false }, 1000)).toBe(2)
  })
})

describe('bestZoom', () => {
  const at = (zoom: number, height: number, overflows = false) => ({
    zoom,
    heights: [height],
    overflows,
  })

  it('keeps the type large when that costs no page', () => {
    expect(bestZoom([at(1, 900), at(0.8, 900), at(0.6, 900)], 1000)).toBe(1)
  })

  it('shrinks to bring two pages down to one', () => {
    expect(bestZoom([at(1, 1500), at(0.8, 1500), at(0.6, 1500)], 1000)).toBe(0.6)
  })

  it('does not shrink the lot to save one page of many', () => {
    expect(bestZoom([at(0.8, 11000), at(0.55, 14500)], 1000)).toBe(0.8)
  })

  it('passes over a width the sheet sticks out of, unless they all are', () => {
    expect(bestZoom([at(1, 900, true), at(0.8, 900)], 1000)).toBe(0.8)
    expect(bestZoom([at(1, 900, true), at(0.8, 900, true)], 1000)).toBe(0.8)
  })
})

describe('fitSheet', () => {
  afterEach(() => vi.restoreAllMocks())

  // jsdom lays nothing out, so each element says how tall it is.
  const build = (html: string) => {
    const sheet = document.createElement('div')
    sheet.innerHTML = html
    vi.spyOn(HTMLElement.prototype, 'offsetHeight', 'get').mockImplementation(function (
      this: HTMLElement
    ) {
      return Number(this.dataset.h || 0)
    })
    return sheet
  }
  const kept = (sheet: HTMLElement) =>
    Array.from(sheet.querySelectorAll('[data-print-keep]')).map((element) => element.id)

  it('lays the sheet out wider than the page and scales it down to it', () => {
    const sheet = build('')
    expect(fitSheet(sheet, page, 'small')).toBe(0.6)
    expect(sheet.style.width).toBe('1166px')
    expect(sheet.style.zoom).toBe('0.6')
    expect(fitSheet(sheet, page, 'large')).toBe(1)
    expect(sheet.style.width).toBe('700px')
  })

  it('works out the size itself when asked to fit', () => {
    const sheet = build('<section class="gc-print-page"></section>')
    sheet.dataset.h = '1500'
    expect(fitSheet(sheet, page, 'fit')).toBe(0.65)
  })

  it('keeps the largest boxes that are small beside the page in one piece', () => {
    const sheet = build(
      `<div id="page" data-h="900">
         <div id="panel" data-h="300"><p id="line" data-h="20"></p></div>
         <div id="tall" data-h="600"><p id="row" data-h="30"></p></div>
         <span id="unseen"></span>
       </div>`
    )
    fitSheet(sheet, page, 'large')
    expect(kept(sheet)).toEqual(['panel', 'row'])
  })

  it('lets a list break between its rows', () => {
    const sheet = build(
      `<div class="gc-list" id="list" data-h="200"><div id="rows" data-h="180">
         <div id="r1" data-h="90"></div><div id="r2" data-h="90"></div></div></div>
       <table id="table" data-h="200"><tbody id="body" data-h="200"><tr id="tr" data-h="50"></tr></tbody></table>`
    )
    fitSheet(sheet, page, 'large')
    expect(kept(sheet)).toEqual(['r1', 'r2', 'tr'])
  })

  it('measures the paper at full size, however small the preview is', () => {
    const paper = document.createElement('div')
    paper.style.zoom = '0.4'
    const sheet = build('')
    paper.append(sheet)
    const seen = new Set<string>()
    vi.spyOn(HTMLElement.prototype, 'scrollWidth', 'get').mockImplementation(() => {
      seen.add(paper.style.zoom)
      return 0
    })
    fitSheet(sheet, page, 'fit')
    expect([...seen]).toEqual(['1'])
    expect(paper.style.zoom).toBe('0.4')
  })

  it('forgets the marks of the last layout', () => {
    const sheet = build('<div id="a" data-h="100"></div>')
    fitSheet(sheet, page, 'large')
    sheet.querySelector<HTMLElement>('#a')!.dataset.h = '900'
    fitSheet(sheet, page, 'large')
    expect(kept(sheet)).toEqual([])
  })
})
