import mermaid from 'mermaid'
import { describe, expect, it } from 'vitest'
import { renderMermaid, type MermaidTheme } from './mermaid'
import { tidyDiagram } from './tidyDiagram'

// Real Mermaid (mermaid.test.ts mocks it): what a diagram's own config can and
// can't change, and what the output holds.

const LABEL = '<b style="color:red">Bold</b>'
let n = 0
const render = (source: string, theme: MermaidTheme = 'classic-dark') =>
  renderMermaid(`real-${++n}`, source, theme)
const rootStyle = async (source: string, theme?: MermaidTheme) =>
  (await render(source, theme)).querySelector('svg')!.getAttribute('style')
const html = (nodes: DocumentFragment) => {
  const div = document.createElement('div')
  div.append(nodes.cloneNode(true))
  return div.innerHTML
}

// One of each diagram type, using what each draws with, links included.
const DIAGRAMS: [string, string][] = [
  [
    'flowchart',
    'flowchart TD\n  A[Start] --> B{Is it?}\n  B -->|Yes| C([Round])\n  B -.-> D[(DB)]\n' +
      '  C ==> E((Circle))\n  subgraph S [Group]\n    F>Flag] --- G{{Hex}}\n  end\n  E --> F\n' +
      '  click A href "https://example.com"\n  classDef hot fill:#f96,stroke:#333,stroke-width:2px\n' +
      '  class G hot\n  style F fill:#bbf,stroke-dasharray: 5 5\n  linkStyle 0 stroke:#f00',
  ],
  [
    'flowchart with label links',
    'flowchart LR\n  A["<a href=https://example.com>site</a> <b>b</b> <i>i</i> <u>u</u>"] --> B\n' +
      '  B["`[md](https://example.com) **b**`"]',
  ],
  [
    'sequence diagram',
    'sequenceDiagram\n  autonumber\n  participant A as Alice\n  actor B as Bob\n  A->>B: Hello\n' +
      '  Note over A,B: A note\n  loop Every minute\n    A-)B: ping\n  end\n  alt ok\n' +
      '    B->>A: yes\n  else no\n    B-xA: no\n  end\n  rect rgb(200, 150, 255)\n' +
      '    A->>A: self\n  end',
  ],
  [
    'class diagram',
    'classDiagram\n  class Animal {\n    +String name\n    +eat() void\n  }\n  Animal <|-- Duck\n' +
      '  Animal *-- Leg\n  Animal o-- Tail : has\n  <<interface>> Duck\n  note for Duck "quacks"',
  ],
  [
    'state diagram',
    'stateDiagram-v2\n  [*] --> Still\n  Still --> Moving : push\n  state Moving {\n' +
      '    [*] --> Slow\n    Slow --> Fast\n  }\n  state fork <<fork>>\n  Moving --> fork\n' +
      '  fork --> Crash\n  note right of Crash : boom\n  Crash --> [*]',
  ],
  [
    'ER diagram',
    'erDiagram\n  CUSTOMER ||--o{ ORDER : places\n  ORDER ||--|{ LINE : contains\n' +
      '  CUSTOMER {\n    string name PK\n    int age\n  }',
  ],
  ['pie chart', 'pie showData\n  title Pets\n  "Dogs" : 386\n  "Cats" : 85'],
  [
    'timeline',
    'timeline\n  title History\n  section Early\n    2002 : LinkedIn\n    2004 : Facebook : Google',
  ],
  [
    'git graph',
    'gitGraph\n  commit\n  branch develop\n  checkout develop\n  commit tag: "v1"\n' +
      '  checkout main\n  merge develop\n  commit type: HIGHLIGHT',
  ],
  [
    'quadrant chart',
    'quadrantChart\n  title Reach\n  x-axis Low --> High\n  y-axis Low --> High\n' +
      '  quadrant-1 Expand\n  quadrant-2 Promote\n  quadrant-3 Re-evaluate\n  quadrant-4 Improve\n' +
      '  Campaign A: [0.3, 0.6]',
  ],
  [
    'requirement diagram',
    'requirementDiagram\n  requirement test_req {\n    id: 1\n    text: the test text.\n' +
      '    risk: high\n    verifymethod: test\n  }\n  element test_entity {\n    type: simulation\n' +
      '  }\n  test_entity - satisfies -> test_req',
  ],
  [
    'XY chart',
    'xychart-beta\n  title "Sales"\n  x-axis [jan, feb, mar]\n  y-axis "Revenue" 0 --> 100\n' +
      '  bar [50, 60, 70]\n  line [40, 65, 80]',
  ],
  ['sankey diagram', 'sankey-beta\n  A,B,10\n  A,C,5\n  B,D,7'],
  ['block diagram', 'block-beta\n  columns 3\n  a b c\n  d["Long"]:2 e\n  a --> b'],
  ['packet diagram', 'packet-beta\n  0-15: "Source Port"\n  16-31: "Destination Port"'],
  ['journey', 'journey\n  title Day\n  section Work\n    Make tea: 5: Me\n    Work: 1: Me, Cat'],
  ['mindmap', 'mindmap\n  root((Root))\n    A\n      A1\n    B[Square]'],
  ['kanban board', 'kanban\n  Todo\n    [Write]\n  Done\n    [Ship]'],
  [
    'architecture diagram',
    'architecture-beta\n  group api(cloud)[API]\n  service db(database)[Database] in api\n' +
      '  service server(server)[Server] in api\n  db:L -- R:server',
  ],
  [
    'C4 diagram',
    'C4Context\n  title System\n  Person(user, "User")\n  System(sys, "System")\n' +
      '  Rel(user, sys, "Uses")',
  ],
]

describe('renderMermaid with real Mermaid', () => {
  it.each([
    ['classic', '#ececff'],
    ['classic-dark', '#1f2020'],
  ] as const)('draws nodes in the %s theme colours', async (theme, fill) => {
    expect(await rootStyle('flowchart LR\n  A --> B', theme)).toContain(`--mermaid-mainBkg,${fill}`)
  })

  it("keeps the theme's colours and font against a diagram's own", async () => {
    const svg = html(
      await render(
        '%%{init: {"themeVariables": {"mainBkg": "#ff0000"}, "fontFamily": "Papyrus", ' +
          '"themeCSS": "rect{fill:red}"}}%%\nflowchart LR\n  A --> B'
      )
    )
    expect(svg).toContain('--mermaid-mainBkg,#1f2020')
    expect(svg).not.toMatch(/ff0000|Papyrus|fill:red/)
    expect(svg).not.toContain('<style')
  })

  it.each([
    ['an init directive', '%%{init: {"theme": "forest"}}%%\n'],
    ['a flowchart init directive', '%%{init: {"flowchart": {"theme": "dark"}}}%%\n'],
    ['config frontmatter', '---\nconfig:\n  theme: neutral\n---\n'],
  ])("keeps the app's theme against %s", async (_, config) => {
    const style = await rootStyle(`${config}flowchart LR\n  A --> B`, 'classic')
    expect(style).toBe(await rootStyle('flowchart LR\n  A --> B', 'classic'))
    expect(style).toContain('--mermaid-mainBkg,#ececff')
  })

  it('rejects a bad diagram and leaves nothing on the page', async () => {
    const before = document.body.innerHTML
    await expect(render('flowchart LR\n  A -->')).rejects.toThrow(/line 2/)
    expect(document.body.innerHTML).toBe(before)
  })

  it.each(DIAGRAMS)('passes a %s through tidyDiagram unchanged', async (_, source) => {
    await render(source) // sets Mermaid up as the app does
    const { svg } = await mermaid.render(`raw-${++n}`, source)
    const t = document.createElement('template')
    t.innerHTML = svg
    expect(t.content.querySelector('svg')).not.toBeNull()
    // Apart from where its links open, which tidyDiagram decides.
    const withoutTargets = (nodes: DocumentFragment) => {
      nodes.querySelectorAll('a').forEach((a) => {
        a.removeAttribute('target')
        a.removeAttribute('rel')
      })
      return html(nodes)
    }
    expect(withoutTargets(tidyDiagram(svg))).toBe(withoutTargets(t.content))
  })

  it('keeps web and app links, drops script links, and draws no images', async () => {
    const out = await render(
      'flowchart LR\n  A["<img src=/x.png>"] --> B --> C\n' +
        '  click A href "https://example.com"\n  click B href "/campaigns/x"\n' +
        '  click C href "javascript:alert(1)"'
    )
    const hrefs = [...out.querySelectorAll('a')].map((a) => a.getAttribute('href'))
    expect(hrefs).toEqual(['https://example.com', '/campaigns/x'])
    expect(out.querySelector('a')?.getAttribute('target')).toBe('_blank')
    expect(out.querySelector('img, image')).toBeNull()
  })

  it('keeps links written in labels, as HTML or markdown', async () => {
    const out = await render(
      'flowchart LR\n  A["<a href=https://example.com>site</a> <a href=javascript:alert(1)>x</a>"]\n' +
        '  A --> B["`[lore](/campaigns/x) [away](https://example.org) [bad](notes.md)`"]'
    )
    const links = [...out.querySelectorAll('a')].map((a) => [
      a.getAttribute('href'),
      a.getAttribute('target'),
    ])
    expect(links).toContainEqual(['https://example.com', '_blank'])
    expect(links).toContainEqual(['/campaigns/x', null])
    expect(links).toContainEqual(['https://example.org', '_blank'])
    for (const [href] of links) expect(href === null || /^(https:|\/)/.test(href)).toBe(true)
  })

  it.each([
    [
      'flowchart',
      '%%{init: {"securityLevel": "loose", "imageLabels": true, "htmlLabels": true}}%%\n' +
        'flowchart LR\n' +
        '  A["<a href=javascript:alert(1)>a</a> <script>alert(1)</script> <svg onload=alert(1)>"]\n' +
        '  B["<img src=x onerror=alert(1)> <iframe src=javascript:alert(1)></iframe>"]\n' +
        '  C["[md](javascript:alert(1)) ![i](https://x.example/t.png)"]\n' +
        '  E["<math><mtext><table><mglyph><xmp><img src=x onerror=alert(1)></xmp>"]\n' +
        '  A --> B --> C --> D --> E\n' +
        '  click A callback "tip"\n  click B href "  JavaScript:alert(1)"\n' +
        '  click C href "data:text/html,<script>alert(1)</script>"\n' +
        '  click D href "https://example.com"',
    ],
    [
      'sequence diagram',
      'sequenceDiagram\n  participant A as <img src=x onerror=alert(1)>\n' +
        '  link A: Bad @ javascript:alert(1)\n  links A: {"Worse": "vbscript:msgbox(1)"}\n' +
        '  A->>B: <script>alert(1)</script>',
    ],
  ])('keeps a hostile %s to drawing', async (_, source) => {
    const out = await render(source)
    expect(out.querySelector('svg')).not.toBeNull()
    for (const el of out.querySelectorAll('*')) {
      expect(el.namespaceURI).toBe('http://www.w3.org/2000/svg')
      for (const name of el.getAttributeNames()) {
        const value = (el.getAttribute(name) ?? '').replace(/[\s\u0000-\u001f]/g, '')
        expect(name.toLowerCase()).not.toMatch(/^on/)
        expect(value).not.toMatch(/javascript:|vbscript:|data:text\/html|expression\(/i)
        expect(value).not.toMatch(/url\((?!['"]*#)/i)
        if (/href$/.test(name) && el.localName === 'a') expect(value).toMatch(/^(https?:|\/)/)
      }
    }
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
    const out = await render(source)
    expect(out.querySelector('foreignObject, b, div, span')).toBeNull()
    expect(out.querySelector('text')?.textContent).toContain('Bold')
  })

  it('draws a journey task as SVG text', async () => {
    const out = await render('journey\n  title Day\n  section Work\n    Make tea: 5: Me')
    expect(out.querySelector('foreignObject')).toBeNull()
    const texts = [...out.querySelectorAll('text')].map((el) => el.textContent)
    expect(texts).toContain('Make tea')
  })
})
