import type { ComponentProps } from 'react'
import { describe, it, expect, vi } from 'vitest'
import { render, screen, within, fireEvent } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import WikiMarkdown from './WikiMarkdown'

const CASTLE = { id: 'p-castle', title: 'The Castle', slug: 'the-castle' }

function renderMd(props: ComponentProps<typeof WikiMarkdown>) {
  return render(
    <MemoryRouter>
      <WikiMarkdown {...props} />
    </MemoryRouter>
  )
}

describe('WikiMarkdown', () => {
  it('renders plain markdown', () => {
    renderMd({ body: '# Hello\n\nSome **bold** text.' })
    expect(screen.getByRole('heading', { name: 'Hello' })).toBeTruthy()
    expect(screen.getByText('bold')).toBeTruthy()
  })

  it('renders a GFM table', () => {
    renderMd({ body: '| A | B |\n|---|---|\n| 1 | 2 |' })
    expect(screen.getByRole('table')).toBeTruthy()
    expect(screen.getByText('A')).toBeTruthy()
    // Columns size to whole words, not a letter or two a line.
    expect(screen.getByRole('table').style.wordBreak).toBe('normal')
    // The note's own `overflow-wrap: anywhere` would shrink the columns too.
    expect(screen.getByRole('table').style.overflowWrap).toBe('break-word')
  })

  // Without campaignId, a resolved link is still a button (no URL to link to).
  it('renders an existing [[wiki link]] as a button and calls onOpenPage when no campaignId', () => {
    const onOpenPage = vi.fn()
    renderMd({ body: 'Go to [[The Castle]].', pages: [CASTLE], onOpenPage })
    const link = screen.getByRole('button', { name: /^The Castle/ })
    fireEvent.click(link)
    expect(onOpenPage).toHaveBeenCalledWith(CASTLE, null, expect.anything())
  })

  // Issue #313 — notes are addressable via ?note=, so a resolvable [[link]] is a
  // real <Link> when campaignId is provided. Middle/ctrl-click opens new tab natively.
  describe('resolved [[wiki link]] with campaignId — real link behavior', () => {
    it('renders as a real link with the correct href', () => {
      const onOpenPage = vi.fn()
      renderMd({ body: 'Go to [[The Castle]].', pages: [CASTLE], campaignId: 'c1', onOpenPage })
      const link = screen.getByRole('link', { name: 'The Castle' })
      expect(link.getAttribute('href')).toBe('/campaigns/c1/notes?note=p-castle')
    })

    it('plain click calls onOpenPage in place (href exists only for native new-tab)', () => {
      const onOpenPage = vi.fn()
      renderMd({ body: 'Go to [[The Castle]].', pages: [CASTLE], campaignId: 'c1', onOpenPage })
      const link = screen.getByRole('link', { name: 'The Castle' })

      // fireEvent.click dispatches a primary (button=0, no modifiers) click.
      // The component's onClick calls e.preventDefault() then openLink().
      fireEvent.click(link)

      expect(onOpenPage).toHaveBeenCalledWith(CASTLE, null, expect.anything())
      // The link href is there to enable native new-tab (middle/ctrl-click),
      // but plain click is handled in JS.
      expect(link.getAttribute('href')).toBe('/campaigns/c1/notes?note=p-castle')
    })

    it('falls back to in-place navigation for an unresolved link (still a button)', () => {
      const onOpenPage = vi.fn()
      renderMd({ body: '[[Nowhere]]', pages: [], campaignId: 'c1', onOpenPage })
      // Unresolved → button, not link.
      const btn = screen.getByRole('button', { name: /^Nowhere/ })
      fireEvent.click(btn)
      expect(onOpenPage).toHaveBeenCalled()
    })

    it('still opens in place on a plain click (link href is for native new-tab only)', () => {
      const onOpenPage = vi.fn()
      renderMd({ body: 'Go to [[The Castle]].', pages: [CASTLE], campaignId: 'c1', onOpenPage })
      fireEvent.click(screen.getByRole('link', { name: 'The Castle' }))
      expect(onOpenPage).toHaveBeenCalledWith(CASTLE, null, expect.anything())
    })
  })

  it('supports [[Target|label]] aliasing', () => {
    const onOpenPage = vi.fn()
    renderMd({ body: '[[The Castle|the keep]]', pages: [CASTLE], onOpenPage })
    const link = screen.getByRole('button', { name: 'the keep' })
    fireEvent.click(link)
    expect(onOpenPage).toHaveBeenCalledWith(CASTLE, null, expect.anything())
  })

  it('resolves links with German special characters (issue #252)', () => {
    // ä/ö/ü/ß must survive slugification so the link matches the backend slug,
    // which keeps Unicode letters (Python \w is Unicode-aware).
    const onOpenPage = vi.fn()
    const breit = { id: 'b1', title: 'Breitfuß', slug: 'breitfuß' }
    const zurich = { id: 'z1', title: 'Zürich Straße', slug: 'zürich-straße' }
    renderMd({
      body: 'See [[Breitfuß]] and [[Zürich Straße]].',
      pages: [breit, zurich],
      onOpenPage,
    })
    fireEvent.click(screen.getByRole('button', { name: 'Breitfuß' }))
    expect(onOpenPage).toHaveBeenCalledWith(breit, null, expect.anything())
    fireEvent.click(screen.getByRole('button', { name: 'Zürich Straße' }))
    expect(onOpenPage).toHaveBeenCalledWith(zurich, null, expect.anything())
  })

  it('escapes backslashes in link text so they cannot break out of the link', () => {
    const onOpenPage = vi.fn()
    // A trailing backslash in the label must not escape the closing bracket of
    // the markdown link we generate; the link stays intact and clickable.
    renderMd({ body: '[[The Castle|the keep\\]]', pages: [CASTLE], onOpenPage })
    const link = screen.getByRole('button', { name: /the keep/ })
    fireEvent.click(link)
    expect(onOpenPage).toHaveBeenCalledWith(CASTLE, null, expect.anything())
  })

  it('renders a missing wiki link distinctly but still clickable', () => {
    const onOpenPage = vi.fn()
    renderMd({ body: '[[Nowhere]]', pages: [], onOpenPage })
    const link = screen.getByRole('button', { name: /^Nowhere/ })
    expect(link).toBeTruthy()
  })

  it('renders a ||GM secret|| as a tinted span keeping the inner text', () => {
    // The owner receives bodies that still contain ||...|| (the backend strips
    // them for everyone else); the markers are dropped and the text styled.
    renderMd({ body: 'The duke is ||a doppelganger|| in disguise.' })
    const secret = screen.getByText('a doppelganger')
    expect(secret.tagName).toBe('SPAN')
    expect(secret.getAttribute('title')).toBe('Only you - hidden from everyone else')
    // The pipe markers themselves are not rendered.
    expect(screen.queryByText(/\|\|/)).toBeNull()
  })

  it('keeps an inline ||secret|| within its surrounding paragraph', () => {
    const { container } = renderMd({ body: 'The duke is ||a doppelganger|| in disguise.' })
    // The secret must not break the sentence into separate paragraphs.
    expect(container.querySelectorAll('p').length).toBe(1)
    // A screen reader is told where the secret starts and ends.
    expect(container.querySelector('p')!.textContent).toBe(
      'The duke is GM secret: a doppelganger end of GM secret in disguise.'
    )
  })

  it("shows a player's escaped pipes as plain text, not a secret", () => {
    const { container } = renderMd({ body: 'a \\|\\| b \\|\\| c' })
    expect(container.querySelector('[title="Only you - hidden from everyone else"]')).toBeNull()
    expect(container.textContent).toBe('a || b || c')
  })

  it('tints only the GM secret beside pipes typed after a backslash', () => {
    const { container } = renderMd({ body: '\\|| we met ||the barkeep|| here' })
    const secrets = container.querySelectorAll('[title="Only you - hidden from everyone else"]')
    expect(secrets).toHaveLength(1)
    expect(secrets[0].textContent).toContain('the barkeep')
    expect(secrets[0].textContent).not.toContain('we met')
  })

  it('tints only the GM block secret below pipes typed after a backslash', () => {
    const { container } = renderMd({ body: '\\|| we met\n\n||the barkeep||\n' })
    const secrets = container.querySelectorAll('[title="Only you - hidden from everyone else"]')
    expect(secrets).toHaveLength(1)
    expect(secrets[0].textContent).toBe('the barkeep')
    expect(container.querySelector('p')!.textContent).toBe('|| we met')
  })

  it('shows the pipes of a secret written inside inline code', () => {
    const { container } = renderMd({ body: 'Run `a ||b|| c` now' })
    expect(container.querySelector('code')!.textContent).toBe('a ||b|| c')
  })

  it('renders a multiline ||GM secret|| as a tinted block keeping all its text', () => {
    const { container } = renderMd({ body: '||\nsecret text\nmore secret text\n||' })
    expect(container.textContent).toContain('secret text')
    expect(container.textContent).toContain('more secret text')
    // The pipe markers themselves are not rendered.
    expect(screen.queryByText(/\|\|/)).toBeNull()
  })

  it('renders markdown inside a multiline secret block', () => {
    const { container } = renderMd({ body: '||\n- one\n- two\n||' })
    const items = container.querySelectorAll('li')
    expect(items.length).toBe(2)
  })

  it('keeps a [[wiki link]] working when it sits next to a secret', () => {
    const onOpenPage = vi.fn()
    renderMd({
      body: '||hidden|| then [[The Castle]].',
      pages: [CASTLE],
      onOpenPage,
    })
    fireEvent.click(screen.getByRole('button', { name: /^The Castle/ }))
    expect(onOpenPage).toHaveBeenCalledWith(CASTLE, null, expect.anything())
    expect(screen.getByText('hidden').tagName).toBe('SPAN')
  })

  it('keeps a [[wiki link]] inside an inline secret working', () => {
    const onOpenPage = vi.fn()
    const { container } = renderMd({
      body: 'Ask about ||**GM:** [[The Castle]] — its vault|| later.',
      pages: [CASTLE],
      onOpenPage,
    })
    // The link resolves instead of leaking its [[brackets]], inside the secret.
    const link = screen.getByRole('button', { name: /^The Castle/ })
    expect(link.closest('span[title]')).toBeTruthy()
    expect(screen.getByText('GM:').tagName).toBe('STRONG')
    expect(container.textContent).not.toMatch(/\[|\]|\|/)
    expect(container.querySelectorAll('p').length).toBe(1)
    fireEvent.click(link)
    expect(onOpenPage).toHaveBeenCalledWith(CASTLE, null, expect.anything())
  })

  it('renders a secret alone on its line as a block with links inside', () => {
    const { container } = renderMd({
      body: 'Intro.\n\n||**GM:** [[The Castle]] is a ruin. **Not yet.**||\n\nOutro.',
      pages: [CASTLE],
    })
    const block = screen.getByText('GM:').closest('section[title]')!
    expect(block).toBeTruthy()
    // A named region, so its start and end are announced.
    expect(screen.getByRole('region', { name: 'GM secret' })).toBe(block)
    expect(block.textContent).toBe('GM: The Castle is a ruin. Not yet.')
    expect(screen.getByRole('button', { name: /^The Castle/ })).toBeTruthy()
    expect(container.querySelectorAll('p').length).toBe(3)
    expect(container.textContent).not.toMatch(/\||\[/)
  })

  it('keeps an inline secret inside a GFM table cell', () => {
    const { container } = renderMd({ body: '| A | B |\n|---|---|\n| ||hid|| | x |' })
    expect(container.querySelectorAll('td').length).toBe(2)
    expect(screen.getByText('hid').tagName).toBe('SPAN')
  })

  describe('secrets for every GM', () => {
    const HINT = 'All GMs - hidden from players'

    it('drops the tag and says who the secret is for', () => {
      const { container } = renderMd({ body: 'The duke is ||@gms a *doppelganger*|| here.' })
      const secret = screen.getByTitle(HINT)
      expect(secret.textContent).toBe('Secret for all GMs: a doppelganger end of GM secret')
      expect(screen.getByText('doppelganger').tagName).toBe('EM')
      expect(container.textContent).not.toMatch(/@gms|\|/)
    })

    it('reads the tag in any case, and with a colon', () => {
      renderMd({ body: 'A ||@GMs: one|| and || @gms two|| here.' })
      expect(screen.getAllByTitle(HINT)).toHaveLength(2)
    })

    it('tints a block of them as its own region', () => {
      renderMd({ body: '||@gms\n# Plan\nThe duke lies.||' })
      const block = screen.getByRole('region', { name: 'Secret for all GMs' })
      expect(block).toHaveTextContent('All GMs')
      expect(within(block).getByRole('heading', { name: 'Plan' })).toBeInTheDocument()
      expect(block.textContent).not.toContain('@gms')
    })

    it('leaves one that only looks tagged as the writer’s own', () => {
      renderMd({ body: 'Ask ||@gmstore|| and ||@gms**now**|| here.' })
      expect(screen.queryByTitle(HINT)).toBeNull()
      expect(screen.getAllByTitle('Only you - hidden from everyone else')).toHaveLength(2)
    })

    it('shows the tag again where a secret cannot be wrapped', () => {
      const { container } = renderMd({ body: 'Run `a ||@gms b|| c`, **x ||@gms y** z|| end' })
      expect(container.querySelector('code')!.textContent).toBe('a ||@gms b|| c')
      expect(container.querySelector('strong')!.textContent).toBe('x ||@gms y')
    })
  })

  it('leaves pipes inside inline code alone', () => {
    renderMd({ body: 'Use `a || b` here.' })
    expect(screen.getByText('a || b').tagName).toBe('CODE')
  })

  it('resolves a pinned [[Title:id-...]] to that page, not the title match', () => {
    // The colliding page is unreachable by title alone; the id gets there.
    const onOpenPage = vi.fn()
    const first = { id: 'p1', title: 'Ancient Ruins', slug: 'ancient-ruins' }
    const second = { id: 'p2', title: 'ancient ruins', slug: 'ancient-ruins-2' }
    renderMd({
      body: 'Go to [[Ancient Ruins:id-p2]].',
      pages: [first, second],
      onOpenPage,
    })
    fireEvent.click(screen.getByRole('button', { name: 'Ancient Ruins' }))
    expect(onOpenPage).toHaveBeenCalledWith(second, null, expect.anything())
  })

  it('follows the id when the link text has gone stale after a rename', () => {
    const onOpenPage = vi.fn()
    const renamed = { id: 'p1', title: 'New Keep', slug: 'new-keep' }
    renderMd({ body: '[[Old Keep:id-p1]]', pages: [renamed], onOpenPage })
    fireEvent.click(screen.getByRole('button', { name: 'Old Keep' }))
    expect(onOpenPage).toHaveBeenCalledWith(renamed, null, expect.anything())
  })

  it('renders a pinned link to a deleted page as broken', () => {
    renderMd({ body: '[[Gone:id-missing]]', pages: [] })
    const link = screen.getByRole('button', { name: /^Gone/ })
    expect(link.getAttribute('title')).toBe('This link points to a page that no longer exists.')
  })

  it('hides the :id- and :#Heading suffixes from the rendered link text', () => {
    renderMd({ body: '[[The Castle:id-p1:#Loot]]', pages: [CASTLE] })
    expect(screen.getByRole('button', { name: /^The Castle/ })).toBeTruthy()
  })

  it('passes a :#Heading through to onOpenPage for a cross-page link', () => {
    const onOpenPage = vi.fn()
    renderMd({ body: '[[The Castle:#Loot]]', pages: [CASTLE], onOpenPage })
    fireEvent.click(screen.getByRole('button', { name: /^The Castle/ }))
    expect(onOpenPage).toHaveBeenCalledWith(CASTLE, 'Loot', expect.anything())
  })

  it('does not navigate for a heading link to the page already open', () => {
    // Same-page heading links scroll in place instead of re-opening the page.
    const onOpenPage = vi.fn()
    renderMd({
      body: '# Loot\n\n[[The Castle:#Loot]]',
      pages: [CASTLE],
      currentPageId: CASTLE.id,
      onOpenPage,
    })
    fireEvent.click(screen.getByRole('button', { name: /^The Castle/ }))
    expect(onOpenPage).not.toHaveBeenCalled()
  })

  it('gives headings an anchor id so :#Heading links can reach them', () => {
    const { container } = renderMd({ body: '# Loot\n\n## Deep Loot' })
    const ids = [...container.querySelectorAll('h1,h2')].map((h) => h.id)
    expect(ids).toEqual(['wiki-h-loot', 'wiki-h-deep%20loot'])
  })

  it('keeps a title containing a colon working as a plain link', () => {
    const onOpenPage = vi.fn()
    const page = { id: 'p9', title: 'Ruins: The Depths', slug: 'ruins-the-depths' }
    renderMd({ body: '[[Ruins: The Depths]]', pages: [page], onOpenPage })
    fireEvent.click(screen.getByRole('button', { name: 'Ruins: The Depths' }))
    expect(onOpenPage).toHaveBeenCalledWith(page, null, expect.anything())
  })

  it('renders a Grimoire embed as a content button, not a wiki link', () => {
    renderMd({ body: 'See [[book:abc123:5]] here.' })
    // Embed renders a labeled link/button; no stub wiki link created.
    expect(screen.getByRole('link')).toBeTruthy()
  })

  it('renders an [[image:ID]] embed as an inline image when given a campaign id', () => {
    const { container } = renderMd({ body: '[[image:img789]]', campaignId: 'camp1' })
    const img = container.querySelector('img')!
    expect(img).toBeTruthy()
    // The src points at the campaign file endpoint for that image.
    expect(img.getAttribute('src')).toContain('/campaigns/camp1/files/img789')
  })

  it('renders a [[file:ID]] embed as an anchor link to the file', () => {
    renderMd({ body: '[[file:doc555]]', campaignId: 'camp1' })
    // A file embed is a real <a> (opens the file in a new tab), not an image.
    const link = screen.getByRole('link')
    expect(link.getAttribute('target')).toBe('_blank')
  })

  // List indentation is styling (index.css scopes it to .wiki-markdown, since the
  // global `*` reset zeroes list padding). jsdom doesn't load that stylesheet, so
  // these lock in the markup contract those rules hang off instead.
  it('wraps rendered markdown in the .wiki-markdown scope the list styles target', () => {
    const { container } = renderMd({ body: '- one\n- two' })
    const scope = container.querySelector('.wiki-markdown')!
    expect(scope).toBeTruthy()
    expect(scope.querySelector('ul')).toBeTruthy()
  })

  it('nests a sub-list inside its parent list item', () => {
    const { container } = renderMd({ body: '- one\n  - nested\n- two' })
    const top = container.querySelector('.wiki-markdown > ul')!
    expect(top.children).toHaveLength(2)
    // The nested <ul> lives inside the first <li>, so `li > ul` indents it.
    expect(top.children[0].querySelector('ul')).toBeTruthy()
    expect(screen.getByText('nested')).toBeTruthy()
  })

  it('renders an ordered list as <ol>', () => {
    const { container } = renderMd({ body: '1. first\n2. second' })
    const ol = container.querySelector('.wiki-markdown ol')!
    expect(ol).toBeTruthy()
    expect(ol.children).toHaveLength(2)
  })

  it('tags task-list items so the bullet can be suppressed', () => {
    const { container } = renderMd({ body: '- [ ] todo\n- [x] done' })
    const items = container.querySelectorAll('li.task-list-item')
    expect(items).toHaveLength(2)
    expect(container.querySelectorAll('input[type="checkbox"]')).toHaveLength(2)
  })

  it('keeps lists indented inside a multiline GM secret block', () => {
    const { container } = renderMd({ body: '||Secret:\n\n- hidden one\n- hidden two||' })
    // The secret block renders its own WikiMarkdown pass, still under the scope.
    expect(container.querySelector('.wiki-markdown ul')).toBeTruthy()
    expect(screen.getByText('hidden one')).toBeTruthy()
  })

  describe('link schemes', () => {
    it.each([
      ['data:text/html,<script>alert(1)</script>'],
      ['vbscript:msgbox(1)'],
      ['javascript:alert(1)'],
      ['steam://run/1'],
    ])('drops the href of a %s link', (url) => {
      renderMd({ body: `[click](${url})` })
      expect(screen.getByText('click').closest('a')!.getAttribute('href')).toBe('')
    })

    it('drops an unsafe image src', () => {
      const { container } = renderMd({ body: '![x](data:image/svg+xml,<svg onload=alert(1)>)' })
      const img = container.querySelector('img')!
      expect(img?.getAttribute('src') || '').toBe('')
    })

    it.each([['https://example.com/a'], ['mailto:gm@example.com'], ['/library'], ['#top']])(
      'keeps a %s link',
      (url) => {
        renderMd({ body: `[ok](${url})` })
        expect(screen.getByText('ok').closest('a')!.getAttribute('href')).toBe(url)
      }
    )

    it('cannot break out of an embed link with a crafted target', () => {
      // A ")" in the target used to end the generated markdown link early and
      // turn the rest into a second, attacker-shaped link.
      renderMd({ body: '[[map:x) [pwn](https://evil.example]]' })
      expect(screen.queryByRole('link', { name: 'pwn' })).toBeNull()
    })
  })
})

describe('WikiMarkdown for screen readers', () => {
  it('moves headings down the outline without changing their tags', () => {
    renderMd({ body: '# Lore\n\n## Places', headingLevelOffset: 2 })
    const lore = screen.getByRole('heading', { level: 3, name: 'Lore' })
    expect(lore.tagName).toBe('H1')
    expect(screen.getByRole('heading', { level: 4, name: 'Places' })).toBeInTheDocument()
  })

  it('leaves headings alone without an offset', () => {
    renderMd({ body: '# Lore' })
    expect(screen.getByRole('heading', { level: 1, name: 'Lore' })).not.toHaveAttribute(
      'aria-level'
    )
  })

  it('says a link to a missing page is missing', () => {
    renderMd({ body: '[[Nowhere]]', pages: [] })
    expect(
      screen.getByRole('button', {
        name: "Nowhere (This page doesn't exist yet - it will be created.)",
      })
    ).toBeInTheDocument()
  })

  it('says an external link opens a new tab', () => {
    renderMd({ body: '[site](https://example.com)' })
    expect(screen.getByRole('link', { name: /^site \(opens in a new tab\)$/ })).toHaveAttribute(
      'target',
      '_blank'
    )
  })
})
