import { useState } from 'react'
import { describe, it, expect, vi, beforeEach } from 'vitest'
import type { Mock } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import ResourcePicker, { type PickedResource, type ResourcePickerProps } from './ResourcePicker'
import { PICKER_TYPES } from './resourcesShared'
import { campaigns, tags } from '../../api'

// The api module is mocked above; reach its helpers as plain vi.fn()s.
const campaignsMock = campaigns as unknown as Record<keyof typeof campaigns, Mock>
const tagsMock = tags as unknown as Record<keyof typeof tags, Mock>
import { UISettingsProvider } from '../../context/UISettingsContext'

vi.mock('../../api', () => ({
  campaigns: { searchResources: vi.fn() },
  tags: {
    list: vi.fn(() => Promise.resolve({ tags: [] })),
    // Every item carrying a tag, across all pages (issue #221).
    allItems: vi.fn(() => Promise.resolve([])),
  },
}))

// searchResources is called for the active type tab only, with the query sent
// to the server. Resolve each call from a per-type fixture so the folder tree
// has real structure. Book subtitles lead with the game system, then nested
// category folders.
const byType = {
  book: [
    {
      resource_type: 'book',
      resource_id: 'b1',
      name: "Player's Handbook",
      subtitle: 'D&D 5e/core',
      category: 'core',
    },
    {
      resource_type: 'book',
      resource_id: 'b2',
      name: 'Curse of Strahd',
      subtitle: 'D&D 5e/adventures/ravenloft',
      category: 'adventure',
    },
    {
      resource_type: 'book',
      resource_id: 'b3',
      name: 'Pathfinder Core',
      // The folder's own name, which need not be the category's.
      subtitle: 'Pathfinder/Rulebooks',
      category: 'core',
    },
  ],
  map: [{ resource_type: 'map', resource_id: 'm1', name: 'Tavern', subtitle: 'dungeons' }],
  token: [],
  audio: [{ resource_type: 'audio', resource_id: 'a1', name: 'Battle Theme', subtitle: '' }],
  model: [{ resource_type: 'model', resource_id: 'x1', name: 'Dragon Mini', subtitle: 'minis' }],
}

beforeEach(() => {
  vi.clearAllMocks()
  campaignsMock.searchResources.mockImplementation((_q: string, type: keyof typeof byType) =>
    Promise.resolve(byType[type] || [])
  )
})

// Controlled wrapper so tests can drive and inspect the selection state.
function Harness(props: Partial<ResourcePickerProps> & { initial?: PickedResource[] }) {
  const [selected, setSelected] = useState<PickedResource[]>(props.initial || [])
  return <ResourcePicker selected={selected} setSelected={setSelected} {...props} />
}

/** The slice of a locale file the tab-label test reads. */
interface Locale {
  campaignEditor?: { resources?: Record<string, string> }
}

describe('ResourcePicker', () => {
  it('loads only the active type on mount, not the whole library', async () => {
    render(<Harness />)
    await waitFor(() => expect(campaigns.searchResources).toHaveBeenCalledWith('', 'book', ''))
    // The other three tabs are fetched when opened, not up front.
    for (const type of ['map', 'token', 'audio']) {
      expect(campaigns.searchResources).not.toHaveBeenCalledWith('', type, '')
    }
  })

  it('fetches the newly selected type when switching tabs', async () => {
    render(<Harness />)
    await screen.findByRole('button', { name: 'Books' })
    await userEvent.click(screen.getByRole('button', { name: 'Maps' }))
    await waitFor(() => expect(campaigns.searchResources).toHaveBeenCalledWith('', 'map', ''))
  })

  it('sends the search query to the server instead of filtering locally', async () => {
    render(<Harness />)
    await screen.findByRole('button', { name: 'Books' })
    await userEvent.type(screen.getByPlaceholderText(/search/i), 'strahd')
    // Debounced, so the query lands as one request rather than one per keystroke.
    await waitFor(() =>
      expect(campaigns.searchResources).toHaveBeenCalledWith('strahd', 'book', '')
    )
  })

  it('passes the campaign system through so container children are scoped', async () => {
    render(<Harness systemId="sys-container" />)
    await waitFor(() =>
      expect(campaigns.searchResources).toHaveBeenCalledWith('', 'book', 'sys-container')
    )
  })

  it('offers book/map/token/audio tabs and no "all" tab', async () => {
    render(<Harness />)
    await screen.findByRole('button', { name: 'Books' })
    expect(screen.getByRole('button', { name: 'Maps' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Tokens' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Audio' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'All' })).not.toBeInTheDocument()
  })

  it('groups books by system then nested folders, revealing items on expand', async () => {
    render(<Harness />)
    // Top level is the game systems, collapsed by default.
    const system = await screen.findByText('D&D 5e')
    expect(screen.getByText('Pathfinder')).toBeInTheDocument()
    // Nested folders and items are hidden until expanded.
    expect(screen.queryByText('adventures')).not.toBeInTheDocument()
    await userEvent.click(system)
    await userEvent.click(screen.getByText('adventures'))
    await userEvent.click(screen.getByText('ravenloft'))
    expect(screen.getByText('Curse of Strahd')).toBeInTheDocument()
  })

  it('selecting a row adds it to the controlled selection', async () => {
    render(<Harness />)
    await userEvent.click(await screen.findByText('D&D 5e'))
    await userEvent.click(screen.getByText('core'))
    await userEvent.click(screen.getByText("Player's Handbook"))
    // Appears in the selected summary with a visibility select.
    expect(screen.getByRole('combobox')).toBeInTheDocument()
  })

  it('pins the campaign system to the top of the book tree', async () => {
    render(<Harness pinSystem="Pathfinder" />)
    await screen.findByText('Pathfinder')
    // The pinned system's folder header comes before the other system's.
    const headers = screen.getAllByText(/D&D 5e|Pathfinder/)
    expect(headers[0]).toHaveTextContent('Pathfinder')
  })

  it('switches to the audio tab and groups ungrouped items under "Other"', async () => {
    render(<Harness />)
    await userEvent.click(await screen.findByRole('button', { name: 'Audio' }))
    // Audio item has an empty subtitle → bucketed under the ungrouped label.
    const other = await screen.findByText('Other')
    await userEvent.click(other)
    expect(screen.getByText('Battle Theme')).toBeInTheDocument()
  })

  it('pre-selects core books when preselectCore and a system are set', async () => {
    render(<Harness systemId="sys1" preselectCore />)
    // Both core books, whatever their folder is called, land in the selection summary,
    // each with its own visibility select.
    await waitFor(() => expect(screen.getAllByRole('combobox')).toHaveLength(2))
  })

  it('excludes already-linked resources from the browser', async () => {
    render(<Harness excludeKeys={new Set(['book:b1'])} />)
    // b1 was the only book under D&D 5e/core, so that leaf folder drops out; the
    // adventures folder under the same system remains.
    await userEvent.click(await screen.findByText('D&D 5e'))
    expect(screen.getByText('adventures')).toBeInTheDocument()
    expect(screen.queryByText('core')).not.toBeInTheDocument()
    expect(screen.queryByText("Player's Handbook")).not.toBeInTheDocument()
  })

  // --- Add by tag (issue #235.8) ---

  describe('add by tag', () => {
    beforeEach(() => {
      tagsMock.list.mockResolvedValue({
        tags: [{ internal: 'strahd', display: 'Strahd', count: 2 }],
      })
    })

    it('shows the tag picker only when tags exist', async () => {
      tagsMock.list.mockResolvedValueOnce({ tags: [] })
      render(<Harness />)
      await screen.findByRole('button', { name: 'Books' })
      expect(screen.queryByLabelText(/add all with tag/i)).not.toBeInTheDocument()
    })

    it('adds every campaign-addable resource carrying the chosen tag', async () => {
      tagsMock.allItems.mockResolvedValue([
        { item_type: 'book', item_id: 'b2' },
        { item_type: 'map', item_id: 'm1' },
        // A system is not a campaign resource and must be skipped.
        { item_type: 'system', item_id: 's9' },
      ])
      render(<Harness />)
      const select = await screen.findByLabelText(/add all with tag/i)
      await userEvent.selectOptions(select, 'strahd')
      await userEvent.click(screen.getByRole('button', { name: 'Add' }))
      // Two addable resources land in the selection (the system is skipped).
      expect(await screen.findByText('Selected (2)')).toBeInTheDocument()
      expect(tags.allItems).toHaveBeenCalledWith('strahd')
      // The book's real name is enriched from the loaded resource set.
      expect(screen.getByText('Curse of Strahd')).toBeInTheDocument()
    })

    it('does not duplicate a resource already selected', async () => {
      tagsMock.allItems.mockResolvedValue([{ item_type: 'map', item_id: 'm1' }])
      render(
        <Harness
          initial={[
            { resource_type: 'map', resource_id: 'm1', name: 'Tavern', visibility: 'public' },
          ]}
        />
      )
      expect(await screen.findByText('Selected (1)')).toBeInTheDocument()
      const select = await screen.findByLabelText(/add all with tag/i)
      await userEvent.selectOptions(select, 'strahd')
      await userEvent.click(screen.getByRole('button', { name: 'Add' }))
      // Still exactly one selected map (no duplicate).
      await waitFor(() => expect(tags.allItems).toHaveBeenCalled())
      expect(screen.getByText('Selected (1)')).toBeInTheDocument()
    })

    it('shows the error and adds nothing when the tag lookup fails', async () => {
      tagsMock.allItems.mockRejectedValue(new Error('Tag lookup failed'))
      render(<Harness />)
      const select = await screen.findByLabelText(/add all with tag/i)
      await userEvent.selectOptions(select, 'strahd')
      await userEvent.click(screen.getByRole('button', { name: 'Add' }))
      expect(await screen.findByRole('alert')).toHaveTextContent('Tag lookup failed')
      expect(screen.getByText('Selected (0)')).toBeInTheDocument()
      // The button is usable again for a retry.
      expect(screen.getByRole('button', { name: 'Add' })).toBeEnabled()
    })
  })
})

describe('ResourcePicker — select a whole folder (issue #555)', () => {
  const folderBox = (name: string) =>
    screen.getByRole('checkbox', { name: `Select everything in ${name}` }) as HTMLInputElement

  it('selects every item in a folder, subfolders included, and clears it again', async () => {
    render(<Harness />)
    await screen.findByText('D&D 5e')
    await userEvent.click(folderBox('D&D 5e'))
    // Player's Handbook (core) and Curse of Strahd (adventures/ravenloft).
    expect(screen.getByText('Selected (2)')).toBeInTheDocument()
    expect(folderBox('D&D 5e')).toBeChecked()
    expect(folderBox('Pathfinder')).not.toBeChecked()

    await userEvent.click(folderBox('D&D 5e'))
    expect(screen.getByText('Selected (0)')).toBeInTheDocument()
  })

  it('does not open or close the folder', async () => {
    render(<Harness />)
    await screen.findByText('D&D 5e')
    await userEvent.click(folderBox('D&D 5e'))
    expect(screen.queryByText('core')).not.toBeInTheDocument()
  })

  it('shows a partial state while only some of the folder is selected', async () => {
    render(<Harness />)
    await userEvent.click(await screen.findByText('D&D 5e'))
    await userEvent.click(screen.getByText('core'))
    await userEvent.click(screen.getByText("Player's Handbook"))
    expect(folderBox('D&D 5e').indeterminate).toBe(true)
    expect(folderBox('D&D 5e')).not.toBeChecked()
    // The subfolder holding only that book is fully selected.
    expect(folderBox('core')).toBeChecked()
    expect(folderBox('core').indeterminate).toBe(false)

    // Ticking the partial folder fills it rather than clearing it.
    await userEvent.click(folderBox('D&D 5e'))
    expect(screen.getByText('Selected (2)')).toBeInTheDocument()
    expect(folderBox('D&D 5e').indeterminate).toBe(false)
  })

  it('keeps the visibility already set on picks inside the folder', async () => {
    render(
      <Harness
        initial={[
          { resource_type: 'book', resource_id: 'b1', name: "Player's Handbook", visibility: 'gm' },
        ]}
      />
    )
    await screen.findByText('D&D 5e')
    await userEvent.click(folderBox('D&D 5e'))
    expect(screen.getByText('Selected (2)')).toBeInTheDocument()
    const visibilities = screen.getAllByRole('combobox', { name: /^Who can see/ })
    expect(visibilities.map((s) => (s as HTMLSelectElement).value)).toEqual(['gm', 'public'])
  })

  it('works on the other tabs too', async () => {
    render(<Harness />)
    await screen.findByText('D&D 5e')
    await userEvent.click(screen.getByRole('button', { name: 'Models' }))
    await userEvent.click(await screen.findByRole('checkbox', { name: /minis/ }))
    expect(screen.getByText('Selected (1)')).toBeInTheDocument()
  })
})

describe('ResourcePicker — type tabs', () => {
  it('labels the Models tab instead of showing its translation key', async () => {
    render(<Harness />)
    expect(await screen.findByRole('button', { name: 'Models' })).toBeInTheDocument()
  })

  it('has a tab label for every type in every language', async () => {
    const locales = import.meta.glob<{ default?: Locale } & Locale>('../../locales/*.json', {
      eager: true,
    })
    const missing: string[] = []
    for (const [file, mod] of Object.entries(locales)) {
      const labels = (mod.default ?? mod).campaignEditor?.resources ?? {}
      for (const type of PICKER_TYPES) {
        if (!labels[`type_${type}`]) missing.push(`${file}: type_${type}`)
      }
      if (!labels.selectFolder) missing.push(`${file}: selectFolder`)
    }
    expect(Object.keys(locales).length).toBeGreaterThan(5)
    expect(missing).toEqual([])
  })

  it('leaves out sections hidden in Settings', async () => {
    render(
      <UISettingsProvider value={{ hide_models: true, hide_tokens: true }}>
        <Harness />
      </UISettingsProvider>
    )
    await screen.findByRole('button', { name: 'Books' })
    expect(screen.getByRole('button', { name: 'Maps' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Models' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Tokens' })).not.toBeInTheDocument()
  })

  it('does not add hidden sections by tag', async () => {
    tagsMock.list.mockResolvedValue({
      tags: [{ internal: 'dragons', display: 'dragons', count: 2 }],
    })
    tagsMock.allItems.mockResolvedValue([
      { item_type: 'model', item_id: 'x1', title: 'Dragon Mini' },
      { item_type: 'map', item_id: 'm1', title: 'Tavern' },
    ])
    render(
      <UISettingsProvider value={{ hide_models: true }}>
        <Harness />
      </UISettingsProvider>
    )
    await userEvent.selectOptions(await screen.findByLabelText(/add all with tag/i), 'dragons')
    await userEvent.click(screen.getByRole('button', { name: 'Add' }))
    expect(await screen.findByText('Selected (1)')).toBeInTheDocument()
    expect(screen.getByText('Tavern')).toBeInTheDocument()
  })
})
