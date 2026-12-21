import { describe, expect, it } from 'vitest'
import { tidyDiagram } from './tidyDiagram'

const SVG_NS = 'http://www.w3.org/2000/svg'

const linked = (href: string) =>
  `<svg><a xlink:href="${href}" target="_self" transform="translate(1, 2)"><g><text>Node</text></g></a></svg>`

const attributes = (out: DocumentFragment) =>
  [...out.querySelectorAll('*')].flatMap((el) => el.getAttributeNames())

/** The fragment written out as HTML and parsed again, as innerHTML would. */
const reparsed = (out: DocumentFragment) => {
  const div = document.createElement('div')
  div.append(out.cloneNode(true))
  const t = document.createElement('template')
  t.innerHTML = div.innerHTML
  return t.content
}

describe('tidyDiagram links', () => {
  it('opens a web address in a new tab, with no opener or referrer', () => {
    const a = tidyDiagram(linked('https://example.com/lore')).querySelector('a')!
    expect(a.getAttribute('xlink:href')).toBe('https://example.com/lore')
    expect(a.getAttribute('target')).toBe('_blank')
    expect(a.getAttribute('rel')).toBe('noopener noreferrer')
  })

  it('leaves a path inside the app opening in place', () => {
    const a = tidyDiagram(linked('/campaigns/abc')).querySelector('a')!
    expect(a.getAttribute('xlink:href')).toBe('/campaigns/abc')
    expect(a.getAttribute('target')).toBeNull()
    expect(a.getAttribute('rel')).toBeNull()
  })

  it.each([
    'javascript:alert(1)',
    'data:text/html,hi',
    '//other.example/x',
    '/\\other.example',
    '/\t/other.example/x',
    '/\n/other.example/x',
    '/\r\\other.example/x',
    'about:blank',
    '#anchor',
    '',
  ])('turns %j into plain text, keeping the node where it was', (href) => {
    const a = tidyDiagram(linked(href)).querySelector('a')!
    expect(a.hasAttribute('xlink:href')).toBe(false)
    expect(a.hasAttribute('href')).toBe(false)
    expect(a.getAttribute('target')).toBeNull()
    expect(a.getAttribute('transform')).toBe('translate(1, 2)')
    expect(a.textContent).toBe('Node')
  })

  it('reads a plain href as well as xlink:href', () => {
    const a = tidyDiagram('<svg><a href="http://example.com">x</a></svg>').querySelector('a')!
    expect(a.getAttribute('target')).toBe('_blank')
  })

  it('drops a non-link href on an <a> while keeping its good one', () => {
    const svg = '<svg><a href="https://example.com" xlink:href="data:image/png,x">x</a></svg>'
    const a = tidyDiagram(svg).querySelector('a')!
    expect(a.getAttribute('href')).toBe('https://example.com')
    expect(a.hasAttribute('xlink:href')).toBe(false)
    expect(a.getAttribute('target')).toBe('_blank')
  })

  it('drops ping, download and xml:base, and a style that positions the link', () => {
    const svg =
      '<svg><a id="a" href="https://example.com" ping="https://x.example/" download="x" ' +
      'xml:base="https://x.example/" style="position:fixed;inset:0">x</a>' +
      '<a id="b" href="/campaigns/x" style="fill:red">y</a></svg>'
    const out = tidyDiagram(svg)
    expect(out.getElementById('a')!.getAttributeNames()).toEqual(['id', 'href', 'target', 'rel'])
    expect(out.getElementById('b')!.getAttribute('style')).toBe('fill:red')
  })

  it('drops a style that positions the drawing itself, keeping other styles', () => {
    const svg =
      '<svg id="s" style="--mermaid-x: 1; POSITION : fixed;inset:0;z-index:99999">' +
      '<a href="https://example.com"><rect id="r" width="100%" height="100%" ' +
      'style="fill:red;--mermaid-label-position:1"/></a></svg>'
    const out = tidyDiagram(svg)
    expect(out.getElementById('s')!.hasAttribute('style')).toBe(false)
    expect(out.getElementById('r')!.getAttribute('style')).toBe(
      'fill:red;--mermaid-label-position:1'
    )
  })
})

describe('tidyDiagram elements', () => {
  it('keeps only SVG drawing elements, dropping the rest with what is inside them', () => {
    const svg =
      '<svg><script>alert(1)</script><style>rect{fill:url(https://x.example/)}</style>' +
      '<rect><animate attributeName="fill" to="red"></animate></rect>' +
      '<circle><animateMotion path="M0,0"></animateMotion>' +
      '<animateTransform attributeName="transform"></animateTransform></circle>' +
      '<a xlink:href="/campaigns/x"><set attributeName="href" to="javascript:alert(1)"></set>' +
      '<text>Go</text></a><discard></discard><image href="/x.png"></image>' +
      '<filter><feImage href="/x.png"></feImage></filter><switch><g></g></switch>' +
      '<FOREIGNOBJECT><div>hi</div></FOREIGNOBJECT><!-- note --><text>Kept</text></svg>' +
      '<script>alert(2)</script><template><img src="x" onerror="alert(3)"></template>' +
      '<p>outside</p>'
    const out = tidyDiagram(svg)
    const names = [...out.querySelectorAll('*')].map((el) => el.localName)
    expect(names).toEqual(['svg', 'rect', 'circle', 'a', 'text', 'text'])
    expect(out.textContent).toBe('GoKept')
    expect(out.querySelector('a')!.getAttribute('xlink:href')).toBe('/campaigns/x')
  })

  it('drops HTML and MathML inside a title or desc, keeping their text', () => {
    const svg =
      '<svg><title>Map <b>bold</b><img src=x onerror="alert(1)"></title>' +
      '<desc>About <math><mi>x</mi></math></desc><text>A</text></svg>'
    const out = tidyDiagram(svg)
    expect(out.querySelector('title')!.textContent).toBe('Map ')
    expect(out.querySelector('desc')!.textContent).toBe('About ')
    for (const el of out.querySelectorAll('*')) expect(el.namespaceURI).toBe(SVG_NS)
  })

  it.each(['xmp', 'noembed', 'noframes', 'noscript', 'plaintext', 'style', 'iframe'])(
    'survives a %s mutation-XSS payload, even parsed a second time',
    (tag) => {
      const payload =
        `<math><mtext><table><mglyph><${tag}><img src=x onerror=alert(1)></${tag}>` +
        '</mglyph></table></mtext></math>'
      for (const svg of [
        payload,
        `<svg>${payload}<text>A</text></svg>`,
        `<svg><title>${payload}</title><desc>${payload}</desc></svg>`,
      ]) {
        const out = tidyDiagram(svg)
        for (const tree of [out, reparsed(out)]) {
          for (const el of tree.querySelectorAll('*')) expect(el.namespaceURI).toBe(SVG_NS)
          expect(attributes(tree).filter((n) => /^on/i.test(n))).toEqual([])
          expect(tree.querySelector('img, math, table')).toBeNull()
        }
      }
    }
  )
})

describe('tidyDiagram attributes', () => {
  it('strips every event handler attribute', () => {
    const svg =
      '<svg onload="alert(1)"><g onclick="alert(2)" ONMOUSEOVER="alert(3)" class="node">' +
      '<a href="https://example.com" onfocus="alert(4)"><text onbegin="alert(5)">x</text></a>' +
      '</g></svg>'
    const out = tidyDiagram(svg)
    expect(attributes(out).filter((n) => n.toLowerCase().startsWith('on'))).toEqual([])
    expect(out.querySelector('g')!.getAttribute('class')).toBe('node')
    expect(out.querySelector('a')!.getAttribute('href')).toBe('https://example.com')
  })

  it('keeps in-document references and drops every other href, src and data', () => {
    const svg =
      '<svg><use id="a" href="#marker"></use><use id="b" xlink:href="#marker"></use>' +
      '<use id="c" href="data:image/svg+xml,<svg onload=alert(1)>"></use>' +
      '<use id="d" xlink:href="https://x.example/s.svg#a"></use>' +
      '<textPath id="e" href="/api/secret" src="x.png"></textPath>' +
      '<g id="g" data="x" target="_blank" rel="opener"></g></svg>'
    const out = tidyDiagram(svg)
    const names = (id: string) => out.getElementById(id)!.getAttributeNames()
    expect(names('a')).toEqual(['id', 'href'])
    expect(names('b')).toEqual(['id', 'xlink:href'])
    for (const id of ['c', 'd', 'e', 'g']) expect(names(id)).toEqual(['id'])
  })

  it('drops attributes Mermaid never writes', () => {
    const svg =
      '<svg><rect id="r" x="1" width="2" fill="red" attributeName="href" formaction="/x" ' +
      'xml:base="https://x.example/" filter="url(#f)" requiredExtensions="x" lang="en"></rect></svg>'
    expect(tidyDiagram(svg).getElementById('r')!.getAttributeNames()).toEqual([
      'id',
      'x',
      'width',
      'fill',
    ])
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
    const out = tidyDiagram(svg)
    expect(out.querySelector('a')!.getAttributeNames()).toEqual([])
    expect(out.querySelector('g')!.getAttributeNames()).toEqual(['class'])
  })

  it("keeps the root's CSS variables and drops styling that fetches or runs code", () => {
    const vars =
      'max-width:500px;--_mb:var(--mermaid-mainBkg,#1f2020);' +
      '--_ds:var(--mermaid-dropShadow,drop-shadow(4px 4px 0 rgb(0 0 0 / 0.1)))'
    const unsafe = [
      'fill:url(https://x.example/t.png)',
      'width:expression(alert(1))',
      'fill:u\\72l(https://x.example/)',
      'fill:image-set("x.png" 1x)',
      'fill:-webkit-image-set(url(x.png) 1x)',
      'fill:image("x.png")',
      'fill:cross-fade(50% "a.png", "b.png")',
      'fill:src("x.png")',
    ]
    const svg =
      `<svg style="${vars}"><path id="a" marker-end="url(#arrow)" fill="url( '#grad' )"></path>` +
      '<rect id="c" fill="url(//x.example/t.svg#g)"></rect>' +
      '<rect id="d" cursor="url(https://x.example/c.cur), auto"></rect>' +
      '<rect id="e" stroke="u\\72l(https://x.example/)"></rect>' +
      unsafe.map((s, i) => `<rect id="s${i}" style='${s}'></rect>`).join('') +
      '</svg>'
    const out = tidyDiagram(svg)
    expect(out.querySelector('svg')!.getAttribute('style')).toBe(vars)
    expect(out.getElementById('a')!.getAttribute('marker-end')).toBe('url(#arrow)')
    expect(out.getElementById('a')!.getAttribute('fill')).toBe("url( '#grad' )")
    for (const id of ['c', 'd', 'e', ...unsafe.map((_, i) => `s${i}`)]) {
      expect(out.getElementById(id)!.getAttributeNames()).toEqual(['id'])
    }
  })

  it('leaves a backslash alone outside CSS', () => {
    const svg = '<svg><g id="g" data-id="C:\\maps" aria-label="a\\b"></g></svg>'
    expect(tidyDiagram(svg).getElementById('g')!.getAttributeNames()).toEqual([
      'id',
      'data-id',
      'aria-label',
    ])
  })
})
