import { describe, it, expect, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import MarkdownBookPage from './MarkdownBookPage'
import type { TocNode } from './TocEntry'

vi.mock('react-i18next', () => ({ useTranslation: () => ({ t: (k: string) => k }) }))

const onSelectHeading = vi.fn()

const show = (text: string, page = 1, toc: TocNode[] = []) =>
  render(<MarkdownBookPage text={text} page={page} toc={toc} onSelectHeading={onSelectHeading} />)

describe('MarkdownBookPage', () => {
  it('draws headings one level below the book title', () => {
    show('# Spells\n\n###### Notes')
    expect(screen.getByRole('heading', { name: 'Spells', level: 2 }).tagName).toBe('H1')
    expect(screen.getByRole('heading', { name: 'Notes', level: 6 })).toBeInTheDocument()
  })

  it('draws a table, keeping its column alignment', () => {
    show('| Spell | Level |\n| --- | ---: |\n| Fireball | 3 |')
    expect(screen.getByRole('columnheader', { name: 'Spell' }).style.textAlign).toBe('left')
    expect(screen.getByRole('cell', { name: '3' }).style.textAlign).toBe('right')
  })

  it('draws lists, emphasis, quotes, rules and code', () => {
    const { container } = show(
      '- **Verbal**\n- Somatic\n\n> A bright streak\n\n---\n\n`8d6`\n\n```\nroll 8d6\n```'
    )
    expect(screen.getAllByRole('listitem')).toHaveLength(2)
    expect(screen.getByText('Verbal').tagName).toBe('STRONG')
    expect(container.querySelector('blockquote')).toHaveTextContent('A bright streak')
    expect(screen.getByRole('separator')).toBeInTheDocument()
    expect(screen.getByText('8d6').tagName).toBe('CODE')
    expect(container.querySelector('pre')).toHaveTextContent('roll 8d6')
  })

  it('opens a full address in a new tab', () => {
    show('[SRD](https://example.com/srd)')
    const link = screen.getByRole('link', { name: /SRD/ })
    expect(link).toHaveAttribute('href', 'https://example.com/srd')
    expect(link).toHaveAttribute('target', '_blank')
    expect(link).toHaveAttribute('rel', 'noopener noreferrer')
    // Nothing visible follows the link's own text.
    expect(link.firstChild).toHaveTextContent(/^SRD$/)
    expect(link.childNodes).toHaveLength(2)
  })

  it('leaves links to other files, headings and scripts as text', () => {
    const { container } = show('[file](other.md) [heading](#fireball) [bad](javascript:alert(1))')
    expect(screen.queryByRole('link')).not.toBeInTheDocument()
    expect(container).toHaveTextContent('file heading bad')
  })

  it('never fetches an image or renders raw HTML', () => {
    const { container } = show('![A dragon](https://example.com/d.png)\n\n<img src="x" id="raw">')
    expect(screen.getByText('A dragon')).toBeInTheDocument()
    expect(container.querySelector('img')).toBeNull()
    expect(container).toHaveTextContent('<img src="x" id="raw">')
  })

  it('keeps the lines of a stat block apart', () => {
    const { container } = show('**Fireball**\nLevel: 3\nRange: 150 ft')
    expect(container.querySelectorAll('p br')).toHaveLength(2)
  })

  it('breaks lines at <br> and reads loose bold, in a table too', () => {
    const { container } = show('| **Omens ** |\n| --- |\n| one<br />two |')
    expect(screen.getByText('Omens').tagName).toBe('STRONG')
    expect(container.querySelectorAll('td br')).toHaveLength(1)
    expect(container).not.toHaveTextContent('<br')
  })

  it('fills a [TOC] line with the headings of the book', async () => {
    const child: TocNode = { title: 'Omens', page: 4, level: 2, position: 0, children: [] }
    const toc: TocNode[] = [{ title: 'Doom', page: 3, level: 1, position: 0, children: [child] }]
    show('[TOC]', 1, toc)
    const contents = screen.getByRole('navigation', { name: 'toc.sidebarTitle' })
    expect(contents).toHaveTextContent('DoomOmens')
    await userEvent.click(screen.getByRole('button', { name: 'Omens' }))
    expect(onSelectHeading).toHaveBeenCalledWith(child)
  })

  it('leaves no trace of a [TOC] line in a book without headings', () => {
    const { container } = show('[toc]\n\nBody with [TOC] in it')
    expect(screen.queryByRole('navigation')).not.toBeInTheDocument()
    expect(container.textContent?.trim()).toBe('Body with [TOC] in it')
  })

  it('draws footnotes without dead links or a visible heading', () => {
    const { container } = show('Fire[^1] burns.\n\n[^1]: Player book')
    expect(container.querySelector('sup')).toHaveTextContent('1')
    expect(screen.getByRole('listitem').textContent?.trim()).toBe('Player book')
    expect(screen.queryByRole('link')).not.toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'campaignDetail.tabs.notes' })).toHaveClass(
      'sr-only'
    )
  })

  it('names a link around an image without a description by its address', () => {
    show('[![](https://example.com/d.png)](https://example.com) [![Dragon](d.png)](https://a.test)')
    expect(screen.getByText('https://example.com')).toHaveAttribute('href', 'https://example.com')
    expect(screen.getByRole('link', { name: /Dragon/ })).toBeInTheDocument()
  })

  it('sets frontmatter apart on the first page only', () => {
    const text = '---\ntitle: Spells\n---\n\nBody'
    const { container, unmount } = show(text)
    expect(container.querySelector('pre')?.textContent).toBe('title: Spells')
    expect(screen.queryByRole('separator')).not.toBeInTheDocument()
    unmount()

    const second = show(text, 2)
    expect(second.container.querySelector('pre')).toBeNull()
  })
})
