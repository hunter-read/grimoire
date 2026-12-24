import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import type { ComponentProps } from 'react'
import SheetPrintView from './SheetPrintView'
import { CharacterMediaContext } from '../characterMedia'
import type { CharacterMedia } from '../characterMedia'
import type { SheetDocument } from '../LayoutRenderer'

vi.mock('../../../api', () => ({
  characters: {
    portraitUrl: (id: string) => `/portrait/${id}`,
    imageUrl: (id: string, field: string) => `/image/${id}/${field}`,
  },
}))

const text = (value: string) => ({ text: value })
const field = (name: string, attrs = {}) => ({ tag: 'g-field', attrs: { name, ...attrs } })

// A bit of everything a layout can hold.
const DOCUMENT: SheetDocument = {
  id: 'sheet',
  fields: {
    hero: { type: 'text', label: 'Hero' },
    player: { type: 'text', label: 'Player' },
    might: { type: 'number', label: 'Might' },
    size: { type: 'select', label: 'Size', options: [{ value: 'm', label: 'Medium' }] },
    armour: { type: 'select', label: 'Armour', options: ['Light'] },
    proficient: { type: 'checkbox', label: 'Proficient' },
    story: { type: 'textarea', label: 'Story', format: 'markdown' },
    secret: { type: 'text', label: 'Secret', visible_if: 'might > 90' },
    skills: { type: 'multiselect', label: 'Skills', options: ['Arcana', 'Stealth'] },
    expert: { type: 'multiselect', label: 'Expert', options: ['Arcana', 'Stealth'] },
    slots_used: { type: 'number' },
    gear: {
      type: 'list',
      label: 'Gear',
      columns: [
        { key: 'item', label: 'Item' },
        { key: 'qty', type: 'number', label: 'Qty', readonly: true },
      ],
    },
    loot: { type: 'list', label: 'Loot', columns: [{ key: 'item', label: 'Item' }] },
    order: { type: 'text' },
    kin: { type: 'content_ref', content_type: 'kin', label: 'Kin', allow_freeform: true },
    spells: {
      type: 'content_list',
      content_type: 'spell',
      label: 'Spells',
      display_columns: ['level', 'ritual'],
      per_entry_fields: { ready: { type: 'checkbox', label: 'Ready' } },
    },
    feats: { type: 'content_list', content_type: 'spell', label: 'Feats' },
    crest: { type: 'image', label: 'Crest' },
  },
  computed: { bonus: { label: 'Bonus', formula: 'might - 10' }, blank: { formula: 'missing' } },
  actions: { rest: { label: 'Rest', set: { might: '1' } } },
  content_types: {
    kin: { fields: { name: { type: 'text' }, about: { type: 'textarea', label: 'About' } } },
    spell: {
      compact_display: 'Level {level}',
      fields: {
        name: { type: 'text', label: 'Name' },
        level: { type: 'number', label: 'Level' },
        ritual: { type: 'checkbox', label: 'Ritual' },
        about: { type: 'textarea', label: 'About', format: 'markdown' },
        higher: { type: 'textarea', label: 'Higher levels' },
      },
    },
  },
  styles_css: '.gc-sheet .stat input { font-size: 20px }',
  validators: [{ rule: 'might > 90', message: 'Too weak' }],
  layout_ast: [
    {
      tag: 'g-tabs',
      children: [
        {
          tag: 'g-tab',
          attrs: { title: 'Front' },
          children: [
            field('hero'),
            field('player'),
            field('might', { stepper: 'reset' }),
            field('size'),
            field('armour'),
            field('proficient'),
            field('story'),
            field('secret'),
            { tag: 'g-computed', attrs: { name: 'bonus' } },
            {
              tag: 'p',
              attrs: { 'data-testid': 'values' },
              children: [{ tag: 'g-value', attrs: { name: 'blank' } }],
            },
            { tag: 'g-action', attrs: { name: 'rest' } },
            {
              tag: 'g-tier',
              attrs: { value: 'Arcana', fields: 'skills expert', labels: '-|Prof|Exp' },
            },
            {
              tag: 'g-tier',
              attrs: { value: 'Stealth', fields: 'skills expert', labels: '-|Prof|Exp' },
            },
            { tag: 'g-option', attrs: { field: 'skills', value: 'Arcana', label: 'Arcana box' } },
            { tag: 'g-pips', attrs: { count: '3', value: 'slots_used', label: 'Slot' } },
            { tag: 'g-pips', attrs: { count: '0', value: 'slots_used' } },
            { tag: 'g-portrait' },
          ],
        },
        {
          tag: 'g-tab',
          attrs: { title: 'Back' },
          children: [
            field('gear'),
            field('loot'),
            field('skills'),
            field('kin'),
            field('spells'),
            field('feats'),
            field('crest'),
            {
              tag: 'details',
              children: [{ tag: 'summary', children: [text('More')] }, text('Folded')],
            },
            { tag: 'img', attrs: { src: '/map.png', alt: 'Map', loading: 'lazy' } },
            {
              tag: 'g-order',
              attrs: { field: 'order' },
              children: [{ tag: 'g-order-item', attrs: { key: 'a' }, children: [text('Block A')] }],
            },
          ],
        },
        {
          tag: 'g-tab',
          attrs: { title: 'Magic', visible_if: 'might > 90' },
          children: [text('Spellbook')],
        },
      ],
    },
  ],
}

const DATA = {
  hero: 'A name far too long for the little box it is typed into',
  might: 14,
  size: 'm',
  proficient: true,
  story: 'Born **bold**.',
  skills: ['Arcana'],
  expert: ['Arcana'],
  slots_used: 2,
  gear: [{ item: 'Rope', qty: 2 }],
  kin: { _ref: 'elf' },
  spells: [{ _ref: 'bolt', _per: { ready: true } }, { _ref: 'gone' }],
}
const ENTRIES = {
  elf: { name: 'Elf', about: 'Pointed ears.' },
  bolt: { name: 'Fire Bolt', level: 0, ritual: false, about: 'A *bolt*.', higher: 'More bolts.' },
}

const MEDIA = {
  character: { id: 'c1', name: 'Vex', portrait_path: 'p.webp' },
  readOnly: false,
} as unknown as CharacterMedia

const renderView = (props: Partial<ComponentProps<typeof SheetPrintView>> = {}, media = MEDIA) => {
  const onClose = vi.fn()
  const view = render(
    <CharacterMediaContext.Provider value={media}>
      <SheetPrintView
        name="Vex"
        sheetName="A Sheet"
        document={DOCUMENT}
        data={DATA}
        entries={ENTRIES}
        schemaId="sheet"
        onClose={onClose}
        {...props}
      />
    </CharacterMediaContext.Provider>
  )
  return { ...view, onClose, paper: document.querySelector<HTMLElement>('.sheet-print-paper')! }
}

beforeEach(() => {
  localStorage.clear()
  window.print = vi.fn()
  vi.spyOn(HTMLImageElement.prototype, 'complete', 'get').mockReturnValue(true)
})
afterEach(() => vi.restoreAllMocks())

describe('SheetPrintView', () => {
  it('draws every page that applies, in order, each under its title', () => {
    const { paper } = renderView()
    const pages = Array.from(paper.querySelectorAll('.gc-print-page'))
    expect(pages.map((page) => page.querySelector('h2')?.textContent)).toEqual(['Front', 'Back'])
    expect(within(paper).queryByText('Spellbook')).not.toBeInTheDocument()
    expect(within(paper).queryByText('Secret')).not.toBeInTheDocument()
  })

  it('draws values as text, with nothing to press', () => {
    const { paper } = renderView()
    const hero = within(paper).getByText(DATA.hero)
    expect(hero.tagName).toBe('GC-INPUT')
    expect(within(paper).getByText('14')).toHaveAttribute('type', 'number')
    expect(within(paper).getByText('Medium').tagName).toBe('GC-SELECT')
    expect(within(paper).getByText('bold').tagName).toBe('STRONG')
    expect(within(paper).getByText('Elf').tagName).toBe('GC-INPUT')
    expect(within(paper).getByText('Exp').tagName).toBe('GC-SELECT')
    expect(within(paper).getByText('4')).toBeInTheDocument()

    expect(
      paper.querySelectorAll('button, select, textarea, input:not([type=checkbox])')
    ).toHaveLength(0)
    expect(within(paper).queryByText('Too weak')).not.toBeInTheDocument()
    expect(within(paper).queryByText('characters.entryMissing')).not.toBeInTheDocument()
    expect(paper.querySelector('[data-print-control]')).toBeInTheDocument()
  })

  it('keeps boxes to tick as boxes, none of them greyed out', () => {
    const { paper } = renderView()
    const box = within(paper).getByLabelText('Arcana box')
    expect(box).toBeChecked()
    for (const input of paper.querySelectorAll('input')) expect(input).not.toBeDisabled()
    const slots = [1, 2, 3].map((n) => within(paper).getByLabelText<HTMLInputElement>(`Slot ${n}`))
    expect(slots.map((slot) => slot.checked)).toEqual([true, true, false])
  })

  it('leaves blanks to write in rather than dashes', () => {
    const { paper } = renderView()
    const player = within(paper).getByText('Player').parentElement!
    expect(player.querySelector('gc-input')).toBeEmptyDOMElement()
    expect(paper.textContent).not.toContain('—')
    // An empty list is rows to fill in.
    const loot = within(paper).getByText('Loot').parentElement!
    expect(loot.querySelectorAll('gc-input')).toHaveLength(3)
    const feats = within(paper).getByText('Feats').parentElement!
    expect(feats.querySelectorAll('tbody tr')).toHaveLength(3)
    expect(feats.textContent).toBe('Feats')
  })

  it('unfolds what is folded and loads what is out of view', () => {
    const { paper } = renderView()
    expect(paper.querySelector('details')).toHaveAttribute('open')
    expect(within(paper).getByAltText('Map')).toHaveAttribute('loading', 'eager')
    expect(within(paper).getByText('Block A')).toBeInTheDocument()
  })

  it('draws the portrait, and nothing where there is none', () => {
    const { paper, unmount } = renderView()
    expect(paper.querySelector('.gc-portrait img')).toHaveAttribute('src', '/portrait/c1')
    unmount()
    const none = renderView({}, { ...MEDIA, character: { id: 'c1' } })
    expect(none.paper.querySelector('.gc-portrait')).not.toBeInTheDocument()
  })

  it('uses the desktop layout whatever the screen, in a stylesheet of its own', () => {
    vi.stubGlobal('matchMedia', () => ({
      matches: true,
      addEventListener: () => {},
      removeEventListener: () => {},
    }))
    const phone = { ...DOCUMENT, mobile_layout_ast: [text('Phone sheet')] }
    const { paper } = renderView({ document: phone })
    expect(within(paper).queryByText('Phone sheet')).not.toBeInTheDocument()
    expect(paper.querySelector('.gc-print-sheet')).toBeInTheDocument()
    expect(document.querySelector('style[data-character-sheet]')?.textContent).toContain(
      '.gc-print-sheet .stat :is(input, gc-input)'
    )
    vi.unstubAllGlobals()
  })

  it('heads a sheet without a layout of its own with whose it is', () => {
    const plain = {
      ...DOCUMENT,
      layout_ast: undefined,
      layout: [{ title: 'Basics', fields: ['hero'] }],
    }
    const { paper } = renderView({ document: plain })
    expect(within(paper).getByRole('heading', { level: 1, name: 'Vex' })).toBeInTheDocument()
    expect(within(paper).getByText('A Sheet')).toBeInTheDocument()
    expect(within(paper).getByText('Basics')).toBeInTheDocument()
    expect(within(paper).queryByText('Too weak')).not.toBeInTheDocument()
  })

  it('turns the page and changes the paper, and remembers both', async () => {
    const user = userEvent.setup()
    localStorage.setItem('grimoire-sheet-print', JSON.stringify({ paper: 'a4' }))
    const { paper, unmount } = renderView()
    const rule = () => document.querySelector('style[data-sheet-print]')?.textContent
    expect(rule()).toContain('size: 210mm 297mm')
    const landscape = screen.getByRole('button', { name: 'Landscape' })
    expect(landscape).toHaveAttribute('aria-pressed', 'false')
    await user.click(landscape)
    expect(landscape).toHaveAttribute('aria-pressed', 'true')
    expect(rule()).toContain('size: 297mm 210mm')
    expect(paper.style.width).toBe('297mm')
    await user.selectOptions(screen.getByLabelText('Paper'), 'a5')
    expect(rule()).toContain('size: 210mm 148mm')
    await user.selectOptions(screen.getByLabelText('Size'), 'small')
    expect(paper.querySelector<HTMLElement>('.sheet-print-fit')?.style.zoom).toBe('0.6')

    unmount()
    expect(rule()).toBeUndefined()
    renderView()
    expect(rule()).toContain('size: 210mm 148mm')
  })

  it('adds the full text of what was picked when asked', async () => {
    const user = userEvent.setup()
    const { paper } = renderView()
    expect(within(paper).queryByText('Pointed ears.')).not.toBeInTheDocument()
    await user.click(screen.getByRole('checkbox', { name: 'Add full descriptions' }))
    expect(within(paper).getByText('Pointed ears.')).toBeInTheDocument()
    expect(within(paper).getByRole('heading', { name: 'Fire Bolt' })).toBeInTheDocument()
    expect(within(paper).getByText('bolt').tagName).toBe('EM')
    expect(within(paper).getByText('More bolts.')).toBeInTheDocument()
  })

  it('offers no descriptions where nothing picked has one', () => {
    renderView({ data: { hero: 'Vex' }, entries: {} })
    expect(
      screen.queryByRole('checkbox', { name: 'Add full descriptions' })
    ).not.toBeInTheDocument()
  })

  it('leaves out what stands in for an empty value on the screen', () => {
    const { paper } = renderView({
      document: {
        id: 'bare',
        name: 'Bare',
        fields: {
          kin: { type: 'content_ref', label: 'Kin', content_type: 'kin' },
          marks: { type: 'list', label: 'Marks' },
        },
        content_types: { kin: { label: 'Kin', fields: {} } },
        layout: [{ title: 'Who', fields: ['kin', 'marks'] }],
      } as unknown as SheetDocument,
      data: { kin: { _inline: true, name: '' }, marks: [] },
      entries: {},
    })
    expect(within(paper).getByText('Kin')).toBeInTheDocument()
    expect(within(paper).getByText('Marks')).toBeInTheDocument()
    expect(within(paper).queryByText('Custom entry')).not.toBeInTheDocument()
    expect(within(paper).queryByText(/Nothing here yet/i)).not.toBeInTheDocument()
  })

  it('waits for the pictures, then opens the print dialog', async () => {
    vi.spyOn(HTMLImageElement.prototype, 'complete', 'get').mockReturnValue(false)
    const user = userEvent.setup()
    const { paper } = renderView()
    const button = screen.getByRole('button', { name: 'Print or save as PDF' })
    await user.click(button)
    expect(button).toHaveAttribute('aria-disabled', 'true')
    // Still where the keyboard is, or Escape would no longer close the view.
    expect(button).toHaveFocus()
    await user.click(button)
    expect(window.print).not.toHaveBeenCalled()
    const [first, ...rest] = paper.querySelectorAll('img')
    // One that fails is not waited for either.
    first.dispatchEvent(new Event('error'))
    rest.forEach((image) => image.dispatchEvent(new Event('load')))
    await waitFor(() => expect(window.print).toHaveBeenCalledTimes(1))
    expect(button).toHaveAttribute('aria-disabled', 'false')
    expect(button).toHaveFocus()
  })

  it('prints nothing when closed while it waits', async () => {
    vi.spyOn(HTMLImageElement.prototype, 'complete', 'get').mockReturnValue(false)
    const user = userEvent.setup()
    const { paper, unmount } = renderView()
    const images = Array.from(paper.querySelectorAll('img'))
    await user.click(screen.getByRole('button', { name: 'Print or save as PDF' }))
    unmount()
    images.forEach((image) => image.dispatchEvent(new Event('load')))
    await new Promise((resolve) => setTimeout(resolve, 0))
    expect(window.print).not.toHaveBeenCalled()
  })

  it('does not wait for ever for a picture', async () => {
    vi.spyOn(HTMLImageElement.prototype, 'complete', 'get').mockReturnValue(false)
    renderView()
    vi.useFakeTimers()
    try {
      fireEvent.click(screen.getByRole('button', { name: 'Print or save as PDF' }))
      await act(() => vi.advanceTimersByTimeAsync(7000))
      expect(window.print).not.toHaveBeenCalled()
      await act(() => vi.advanceTimersByTimeAsync(2000))
      expect(window.print).toHaveBeenCalledTimes(1)
    } finally {
      vi.useRealTimers()
    }
  })

  it('names the page after the character and hides the app while open', async () => {
    document.title = 'Grimoire'
    const user = userEvent.setup()
    const { onClose, unmount } = renderView()
    expect(document.title).toBe('Vex')
    expect(document.documentElement).toHaveClass('sheet-printing')
    await user.keyboard('{Escape}')
    expect(onClose).toHaveBeenCalledTimes(1)
    await user.click(screen.getByRole('button', { name: 'Close' }))
    expect(onClose).toHaveBeenCalledTimes(2)
    unmount()
    expect(document.title).toBe('Grimoire')
    expect(document.documentElement).not.toHaveClass('sheet-printing')
  })
})
