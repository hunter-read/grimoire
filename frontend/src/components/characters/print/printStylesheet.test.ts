import { describe, it, expect } from 'vitest'
import { printStylesheet } from './printStylesheet'

const flat = (css: string, landscape?: boolean) =>
  printStylesheet(css, landscape).replace(/\s+/g, ' ').trim()

describe('printStylesheet', () => {
  it('moves the sheet to a scope of its own', () => {
    expect(flat('.gc-sheet .box { color: red }')).toBe('.gc-print-sheet .box { color: red }')
    // Another class that only starts the same way is the sheet's own.
    expect(flat('.gc-sheet .gc-sheet-foot { color: red }')).toContain('.gc-sheet-foot')
  })

  it('has a rule for a control reach what stands in for it', () => {
    expect(flat('.gc-sheet .stat input { font-size: 20px }')).toBe(
      '.gc-print-sheet .stat :is(input, gc-input) { font-size: 20px }'
    )
    expect(flat('.gc-sheet input[type="number"], .gc-sheet select { padding: 0 }')).toBe(
      '.gc-print-sheet :is(input, gc-input)[type="number"], .gc-print-sheet :is(select, gc-select) { padding: 0 }'
    )
    expect(flat('.gc-sheet .a>textarea{padding:0}')).toBe(
      '.gc-print-sheet .a>:is(textarea, gc-textarea) {padding:0}'
    )
  })

  it('leaves a class, an attribute or a string that only names a control alone', () => {
    const css = '.gc-sheet .input .big-input #select [data-k="input"]:not(.textarea) { gap: 1px }'
    expect(flat(css)).toBe(css.replace('.gc-sheet', '.gc-print-sheet'))
  })

  it('copies declarations as they are, strings and brackets included', () => {
    const body = '{ --x: "} input {"; width: calc((100% - 2px) / 3) }'
    expect(flat(`.gc-sheet .a ${body} .gc-sheet .b { gap: 0 }`)).toBe(
      `.gc-print-sheet .a ${body} .gc-print-sheet .b { gap: 0 }`
    )
    expect(flat(".gc-sheet .a { --q: '\\'}' }")).toBe(".gc-print-sheet .a { --q: '\\'}' }")
  })

  describe('media queries', () => {
    const condition = (query: string, landscape?: boolean) =>
      /@container gc-print (.*?) \{ \.gc/.exec(
        flat(`@media ${query} { .gc-sheet input { gap: 0 } }`, landscape)
      )?.[1]
    const always = '(min-width: 0px)'
    const never = '(not (min-width: 0px))'

    it('asks the sheet for its width rather than the window', () => {
      expect(condition('(max-width: 760px)')).toBe('((max-width: 760px))')
      expect(condition('(min-width: 400px) and (max-width: 760px)')).toBe(
        '((min-width: 400px) and (max-width: 760px))'
      )
      expect(condition('(400px <= width <= 700px)')).toBe('((400px <= width <= 700px))')
      expect(condition('(max-width: 300px), (min-width: 900px)')).toBe(
        '((max-width: 300px)) or ((min-width: 900px))'
      )
    })

    it('rewrites the rules inside', () => {
      expect(flat('@media (max-width: 9px) { .gc-sheet input { gap: 0 } }')).toContain(
        '{ .gc-print-sheet :is(input, gc-input) { gap: 0 } }'
      )
    })

    it('applies print rules and drops screen ones', () => {
      expect(condition('print')).toBe(always)
      expect(condition('all')).toBe(always)
      expect(condition('screen')).toBe(never)
      expect(condition('not screen')).toBe(always)
      expect(condition('not print')).toBe(never)
      expect(condition('print and (max-width: 700px)')).toBe('((max-width: 700px))')
      expect(condition('not print and (max-width: 700px)')).toBe('(not ((max-width: 700px)))')
      expect(condition('only screen and (max-width: 700px)')).toBe(never)
    })

    it('settles what is known of paper', () => {
      expect(condition('(prefers-color-scheme: dark)')).toBe(`(${never})`)
      expect(condition('(prefers-color-scheme: light)')).toBe(`(${always})`)
      expect(condition('(hover: hover)')).toBe(`(${never})`)
      expect(condition('(orientation: landscape)')).toBe(`(${never})`)
      expect(condition('(orientation: landscape)', true)).toBe(`(${always})`)
      expect(condition('((max-width: 9px) and (hover: none))')).toBe(
        `(((max-width: 9px) and ${always}))`
      )
      expect(condition('((not (hover: none)))')).toBe(`(((not ${always})))`)
    })

    it('leaves a width that is worked out as it is', () => {
      expect(condition('(min-width: calc(40em + 1px))')).toBe('((min-width: calc(40em + 1px)))')
    })
  })

  it('steps over names with escapes in them', () => {
    expect(flat('.gc-sheet .a\\:input select { gap: 0 }')).toBe(
      '.gc-print-sheet .a\\:input :is(select, gc-select) { gap: 0 }'
    )
    expect(flat('.gc-sheet .\\31 input { gap: 0 }')).toBe('.gc-print-sheet .\\31 input { gap: 0 }')
  })

  it('keeps other groups, their rules rewritten, and statements', () => {
    expect(flat('@supports (display: grid) { .gc-sheet select { gap: 0 } }')).toBe(
      '@supports (display: grid) { .gc-print-sheet :is(select, gc-select) { gap: 0 } }'
    )
    expect(flat('@layer a, b; .gc-sheet p { gap: 0 }')).toBe(
      '@layer a, b; .gc-print-sheet p { gap: 0 }'
    )
    expect(flat('@page { margin: 0 }')).toBe('@page { margin: 0 }')
  })

  it('gives nothing for nothing, and ends on a cut-off rule', () => {
    expect(printStylesheet('')).toBe('')
    expect(() => printStylesheet('.gc-sheet a { --x: "never closed')).not.toThrow()
  })
})
