import { beforeEach, describe, expect, it, vi } from 'vitest'

const mermaid = vi.hoisted(() => ({
  initialize: vi.fn(),
  render: vi.fn(),
}))
vi.mock('mermaid', () => ({ default: mermaid }))

import { mermaidTheme, renderMermaid, tidyDiagram } from './mermaid'

beforeEach(() => {
  vi.clearAllMocks()
  mermaid.render.mockResolvedValue({ svg: '<svg></svg>', diagramType: 'flowchart' })
})

describe('mermaidTheme', () => {
  it('maps light to the classic theme and everything else to classic dark', () => {
    expect(mermaidTheme('light')).toBe('classic')
    expect(mermaidTheme('dark')).toBe('classic-dark')
    expect(mermaidTheme(null)).toBe('classic-dark')
  })
})

describe('renderMermaid', () => {
  it('renders under the strict security level, without images, in the given theme', async () => {
    await expect(renderMermaid('m1', 'flowchart LR\n A-->B', 'classic')).resolves.toBe(
      '<svg></svg>'
    )
    expect(mermaid.initialize).toHaveBeenCalledWith(
      expect.objectContaining({
        startOnLoad: false,
        securityLevel: 'strict',
        imageLabels: false,
        theme: 'classic',
      })
    )
    // A diagram's own config can't undo that, nor Mermaid's defaults.
    const { secure } = mermaid.initialize.mock.calls[0][0] as { secure: string[] }
    expect(secure).toEqual(
      expect.arrayContaining(['secure', 'securityLevel', 'maxTextSize', 'themeVariables'])
    )
    expect(mermaid.render).toHaveBeenCalledWith('m1', 'flowchart LR\n A-->B')
  })

  it("passes on Mermaid's error for a bad diagram", async () => {
    mermaid.render.mockRejectedValue(new Error('Syntax error'))
    await expect(renderMermaid('m2', 'nonsense', 'classic-dark')).rejects.toThrow('Syntax error')
  })
})

const parse = (svg: string) => {
  const t = document.createElement('template')
  t.innerHTML = svg
  return t.content
}

const linked = (href: string) =>
  `<svg><a xlink:href="${href}" target="_self" transform="translate(1, 2)"><g><text>Node</text></g></a></svg>`

describe('tidyDiagram', () => {
  it('opens a web address in a new tab, with no opener or referrer', () => {
    const a = parse(tidyDiagram(linked('https://example.com/lore'))).querySelector('a')!
    expect(a.getAttribute('xlink:href')).toBe('https://example.com/lore')
    expect(a.getAttribute('target')).toBe('_blank')
    expect(a.getAttribute('rel')).toBe('noopener noreferrer')
  })

  it('leaves a path inside the app opening in place', () => {
    const a = parse(tidyDiagram(linked('/campaigns/abc'))).querySelector('a')!
    expect(a.getAttribute('xlink:href')).toBe('/campaigns/abc')
    expect(a.getAttribute('target')).toBeNull()
    expect(a.getAttribute('rel')).toBeNull()
  })

  it.each([
    'javascript:alert(1)',
    'data:text/html,hi',
    '//other.example/x',
    '/\\other.example',
    'about:blank',
    '',
  ])('turns %j into plain text, keeping the node where it was', (href) => {
    const a = parse(tidyDiagram(linked(href))).querySelector('a')!
    expect(a.hasAttribute('xlink:href')).toBe(false)
    expect(a.hasAttribute('href')).toBe(false)
    expect(a.getAttribute('target')).toBeNull()
    expect(a.getAttribute('transform')).toBe('translate(1, 2)')
    expect(a.textContent).toBe('Node')
  })

  it('reads a plain href as well as xlink:href', () => {
    const a = parse(tidyDiagram('<svg><a href="http://example.com">x</a></svg>')).querySelector(
      'a'
    )!
    expect(a.getAttribute('target')).toBe('_blank')
  })

  it('drops HTML labels, form fields and frames, and keeps the rest of the drawing', () => {
    const svg =
      '<svg><g class="node"><rect></rect><switch><foreignObject><div><span>Label</span>' +
      '<form action="/x"><input name="pw"><button>Go</button></form>' +
      '</div></foreignObject><text>Label</text></switch><iframe></iframe></g></svg>'
    const out = parse(tidyDiagram(svg))
    expect(out.querySelector('foreignObject, div, form, input, button, iframe')).toBeNull()
    expect(out.querySelector('rect')).not.toBeNull()
    expect(out.querySelector('switch > text')?.textContent).toBe('Label')
  })

  it('drops script, style, animation and template elements with what is inside them', () => {
    const svg =
      '<svg><script>alert(1)</script><style>rect{fill:url(https://x.example/)}</style>' +
      '<rect><animate attributeName="fill" to="red"></animate></rect>' +
      '<circle><animateMotion path="M0,0"></animateMotion>' +
      '<animateTransform attributeName="transform"></animateTransform></circle>' +
      '<a xlink:href="/campaigns/x"><set attributeName="href" to="javascript:alert(1)"></set>' +
      '<text>Go</text></a><discard></discard>' +
      '<FOREIGNOBJECT><div>hi</div></FOREIGNOBJECT><text>Kept</text></svg>' +
      '<script>alert(2)</script><template><img src="x" onerror="alert(3)"></template>'
    const out = parse(tidyDiagram(svg))
    expect(out.querySelectorAll('*').length).toBe(6) // svg, rect, circle, a, text, text
    expect(out.textContent).toBe('GoKept')
    expect(out.querySelector('a')!.getAttribute('xlink:href')).toBe('/campaigns/x')
  })

  it('strips every event handler attribute', () => {
    const svg =
      '<svg onload="alert(1)"><g onclick="alert(2)" ONMOUSEOVER="alert(3)" class="node">' +
      '<a href="https://example.com" onfocus="alert(4)"><text onbegin="alert(5)">x</text></a>' +
      '</g></svg>'
    const out = parse(tidyDiagram(svg))
    const names = [...out.querySelectorAll('*')].flatMap((el) => el.getAttributeNames())
    expect(names.filter((n) => n.toLowerCase().startsWith('on'))).toEqual([])
    expect(out.querySelector('g')!.getAttribute('class')).toBe('node')
    expect(out.querySelector('a')!.getAttribute('href')).toBe('https://example.com')
  })

  it('keeps in-document references and drops every other href, src and data', () => {
    const svg =
      '<svg><use id="a" href="#marker"></use><use id="b" xlink:href="#marker"></use>' +
      '<use id="c" href="data:image/svg+xml,<svg onload=alert(1)>"></use>' +
      '<use id="d" xlink:href="https://x.example/s.svg#a"></use>' +
      '<image id="e" href="javascript:alert(1)" src="x.png"></image>' +
      '<feImage id="f" xlink:href="/api/secret"></feImage><g id="g" data="x"></g></svg>'
    const out = parse(tidyDiagram(svg))
    const attrs = (id: string) => out.getElementById(id)!.getAttributeNames()
    expect(attrs('a')).toEqual(['id', 'href'])
    expect(attrs('b')).toEqual(['id', 'xlink:href'])
    for (const id of ['c', 'd', 'e', 'f', 'g']) expect(attrs(id)).toEqual(['id'])
  })

  it.each([
    '  javascript:alert(1)',
    'JaVaScRiPt:alert(1)',
    '&#106;avascript:alert(1)',
    'java&#9;script:alert(1)',
    '\u0001javascript:alert(1)',
    'vbscript:msgbox(1)',
    'DATA:text/html,<script>alert(1)</script>',
  ])('drops a script value %j from any attribute', (value) => {
    const svg = `<svg><a href="${value}"><g aria-label="${value}" class="node"></g></a></svg>`
    const out = parse(tidyDiagram(svg))
    expect(out.querySelector('a')!.getAttributeNames()).toEqual([])
    expect(out.querySelector('g')!.getAttributeNames()).toEqual(['class'])
  })

  it("keeps the root's CSS variables and drops styling that fetches or runs code", () => {
    const vars = 'max-width:500px;--_mb:var(--mermaid-mainBkg,#1f2020);--_l:#fff'
    const svg =
      `<svg style="${vars}"><path id="a" marker-end="url(#arrow)" fill="url( '#grad' )"></path>` +
      '<rect id="b" style="fill:url(https://x.example/t.png)"></rect>' +
      '<rect id="c" fill="url(//x.example/t.svg#g)"></rect>' +
      '<rect id="d" style="width:expression(alert(1))"></rect>' +
      '<rect id="e" style="fill:u\\72l(https://x.example/)"></rect></svg>'
    const out = parse(tidyDiagram(svg))
    expect(out.querySelector('svg')!.getAttribute('style')).toBe(vars)
    expect(out.getElementById('a')!.getAttribute('marker-end')).toBe('url(#arrow)')
    expect(out.getElementById('a')!.getAttribute('fill')).toBe("url( '#grad' )")
    for (const id of ['b', 'c', 'd', 'e']) {
      expect(out.getElementById(id)!.getAttributeNames()).toEqual(['id'])
    }
  })

  it('drops a non-link href on an <a> while keeping its good one', () => {
    const svg = '<svg><a href="https://example.com" xlink:href="data:image/png,x">x</a></svg>'
    const a = parse(tidyDiagram(svg)).querySelector('a')!
    expect(a.getAttribute('href')).toBe('https://example.com')
    expect(a.hasAttribute('xlink:href')).toBe(false)
    expect(a.getAttribute('target')).toBe('_blank')
  })

  it('passes renderMermaid output through it', async () => {
    mermaid.render.mockResolvedValue({
      svg: linked('javascript:alert(1)'),
      diagramType: 'flowchart',
    })
    const out = parse(await renderMermaid('m3', 'flowchart LR\n A-->B', 'classic-dark'))
    expect(out.querySelector('a')!.hasAttribute('xlink:href')).toBe(false)
  })
})
