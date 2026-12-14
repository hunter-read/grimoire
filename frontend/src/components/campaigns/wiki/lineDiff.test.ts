import { diffLines } from './lineDiff'

const render = (before: string, after: string) =>
  diffLines(before, after)?.map((l) => `${{ same: ' ', add: '+', remove: '-' }[l.kind]}${l.text}`)

describe('diffLines', () => {
  it('keeps identical text as is', () => {
    expect(render('a\nb', 'a\nb')).toEqual([' a', ' b'])
  })

  it('shows a changed line as removed, then added', () => {
    expect(render('a\nb\nc', 'a\nB\nc')).toEqual([' a', '-b', '+B', ' c'])
  })

  it('finds added and removed lines around kept ones', () => {
    expect(render('one\ntwo\nthree\nfour', 'zero\none\nthree\nfour\nfive')).toEqual([
      '+zero',
      ' one',
      '-two',
      ' three',
      ' four',
      '+five',
    ])
  })

  it('handles empty texts', () => {
    expect(render('', 'new')).toEqual(['-', '+new'])
    expect(render('old', '')).toEqual(['-old', '+'])
  })

  it('gives up on texts too large to compare', () => {
    const a = Array.from({ length: 3000 }, (_, i) => `a${i}`).join('\n')
    const b = Array.from({ length: 3000 }, (_, i) => `b${i}`).join('\n')
    expect(diffLines(a, b)).toBeNull()
  })
})
