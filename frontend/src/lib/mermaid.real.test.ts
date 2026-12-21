import { describe, expect, it } from 'vitest'
import { renderMermaid, type MermaidTheme } from './mermaid'

// Real Mermaid (mermaid.test.ts mocks it): what a diagram's own config can and
// can't change, and what the output holds.

const LABEL = '<b style="color:red">Bold</b>'
let n = 0
const render = (source: string, theme: MermaidTheme = 'classic-dark') =>
  renderMermaid(`real-${++n}`, source, theme)
const fragment = async (source: string, theme?: MermaidTheme) => {
  const t = document.createElement('template')
  t.innerHTML = await render(source, theme)
  return t.content
}

describe('renderMermaid with real Mermaid', () => {
  it.each([
    ['classic', '#ececff'],
    ['classic-dark', '#1f2020'],
  ] as const)('draws nodes in the %s theme colours', async (theme, fill) => {
    const svg = await render('flowchart LR\n  A --> B', theme)
    expect(svg).toContain(`--mermaid-mainBkg,${fill}`)
  })

  it("keeps the theme's colours and font against a diagram's own", async () => {
    const svg = await render(
      '%%{init: {"themeVariables": {"mainBkg": "#ff0000"}, "fontFamily": "Papyrus", ' +
        '"themeCSS": "rect{fill:red}"}}%%\nflowchart LR\n  A --> B'
    )
    expect(svg).toContain('--mermaid-mainBkg,#1f2020')
    expect(svg).not.toMatch(/ff0000|Papyrus|fill:red/)
    expect(svg).not.toContain('<style')
  })

  it('rejects a bad diagram and leaves nothing on the page', async () => {
    const before = document.body.innerHTML
    await expect(render('flowchart LR\n  A -->')).rejects.toThrow(/line 2/)
    expect(document.body.innerHTML).toBe(before)
  })

  it('keeps web and app links, drops script links, and draws no images', async () => {
    const out = await fragment(
      'flowchart LR\n  A["<img src=/x.png>"] --> B --> C\n' +
        '  click A href "https://example.com"\n  click B href "/campaigns/x"\n' +
        '  click C href "javascript:alert(1)"'
    )
    const hrefs = [...out.querySelectorAll('a')].map((a) => a.getAttribute('href'))
    expect(hrefs).toEqual(['https://example.com', '/campaigns/x'])
    expect(out.querySelector('a')?.getAttribute('target')).toBe('_blank')
    expect(out.querySelector('img, image')).toBeNull()
  })

  it.each([
    ['plain', `flowchart LR\n  A["${LABEL}"] --> B`],
    ['an init directive', `%%{init: {"htmlLabels": true}}%%\nflowchart LR\n  A["${LABEL}"] --> B`],
    [
      'a flowchart init directive',
      `%%{init: {"flowchart": {"htmlLabels": true}}}%%\nflowchart LR\n  A["${LABEL}"] --> B`,
    ],
    [
      'config frontmatter',
      `---\nconfig:\n  htmlLabels: true\n  flowchart:\n    htmlLabels: true\n---\nflowchart LR\n  A["${LABEL}"] --> B`,
    ],
  ])('keeps labels as SVG text for %s', async (_, source) => {
    const out = await fragment(source)
    expect(out.querySelector('foreignObject, b, div, span')).toBeNull()
    expect(out.querySelector('text')?.textContent).toContain('Bold')
  })

  it('draws a journey task as SVG text', async () => {
    const out = await fragment('journey\n  title Day\n  section Work\n    Make tea: 5: Me')
    expect(out.querySelector('foreignObject')).toBeNull()
    const texts = [...out.querySelectorAll('text')].map((el) => el.textContent)
    expect(texts).toContain('Make tea')
  })
})
