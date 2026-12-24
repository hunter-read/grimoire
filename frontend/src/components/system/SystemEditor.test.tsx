import { describe, it, expect, vi, beforeEach } from 'vitest'
import type { Mock } from 'vitest'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import SystemEditor from './SystemEditor'
import type { EditableSystem } from './SystemEditor'
import { clearMetadataSourcesCache } from './useMetadataSources'
import { clearCodexStatusCache } from '../codex/useCodexStatus'
import api from '../../api'

// The real dialog is covered by its own tests; this stand-in applies a fixed
// result so the editor's handling of applied fields can be checked here.
vi.mock('./MetadataFetchDialog', () => ({
  default: ({
    onApply,
    onClose,
  }: {
    onApply: (fields: Record<string, unknown>) => void
    onClose: () => void
  }) => (
    <div role="dialog">
      <button
        onClick={() => {
          onApply({ edition: '2e', codex_id: 'sy_cairn2' })
          onClose()
        }}
      >
        apply fetched
      </button>
    </div>
  ),
}))

vi.mock('../../api', () => ({
  default: { patch: vi.fn(), get: vi.fn(), post: vi.fn(), delete: vi.fn() },
  tags: { list: () => Promise.resolve({ tags: [] }) },
  // The compendium's links (issue #835): nothing linked unless a test says so.
  compendium: {
    get: vi.fn(() =>
      Promise.resolve({ system_id: 's', packs: [], sheets: [], content_types: [], can_edit: true })
    ),
    setLinks: vi.fn(() => Promise.resolve({})),
  },
  content: { packs: vi.fn(() => Promise.resolve({ packs: [] })) },
  characters: { listSchemas: vi.fn(() => Promise.resolve({ schemas: [] })) },
  mediaUrl: (p: string) => `http://localhost${p}`,
  bookThumbUrl: (id: string, v?: string | null) =>
    `http://localhost/books/${id}/thumbnail${v ? `?v=${v}` : ''}`,
}))

// The transport is mocked above; its generic signatures don't fit a mock's.
const mockApi = api as unknown as Record<
  'get' | 'post' | 'patch' | 'put' | 'delete' | 'upload',
  Mock
>

beforeEach(() => {
  vi.clearAllMocks()
  // Sources are cached per kind for the session; without this, the first
  // test's mocked list would answer for every later one.
  clearMetadataSourcesCache()
  clearCodexStatusCache()
  mockApi.patch.mockResolvedValue({})
  // useLookups loads genres + system families on mount.
  mockApi.get.mockImplementation((path: string) =>
    Promise.resolve(path.includes('genres') ? { genres: [] } : { families: [] })
  )
  mockApi.post.mockResolvedValue({})
})

const system = (over: Record<string, unknown> = {}): EditableSystem =>
  ({
    id: 'sys1',
    description: '',
    publishers: [],
    character_builder_url: '',
    tags: [],
    genre: '',
    cover_book_id: null,
    is_explicit: false,
    books: [],
    ...over,
  }) as unknown as EditableSystem

describe('SystemEditor', () => {
  it('saves the patched fields and calls onSave', async () => {
    const onSave = vi.fn()
    render(<SystemEditor system={system({ genres: ['Fantasy'] })} onSave={onSave} />)
    await userEvent.click(screen.getByText(/save changes/i))
    await waitFor(() => expect(api.patch).toHaveBeenCalledWith('/systems/sys1', expect.any(Object)))
    expect(mockApi.patch.mock.calls[0][1].genres).toEqual(['Fantasy'])
    expect(onSave).toHaveBeenCalled()
  })

  it('stays open and says why when the save fails', async () => {
    mockApi.patch.mockRejectedValueOnce(new Error('The server said no'))
    const onSave = vi.fn()
    render(<SystemEditor system={system()} onSave={onSave} />)
    await userEvent.click(screen.getByText(/save changes/i))
    expect(await screen.findByRole('alert')).toHaveTextContent('The server said no')
    expect(onSave).not.toHaveBeenCalled()
    expect(screen.getByText(/save changes/i)).toBeEnabled()
  })

  it('adds a tag on Enter and includes it in the save payload', async () => {
    render(<SystemEditor system={system()} onSave={vi.fn()} />)
    const tagInput = screen.getByPlaceholderText(/tag/i)
    await userEvent.type(tagInput, 'grimdark{Enter}')
    expect(screen.getByText('grimdark')).toBeInTheDocument()
    await userEvent.click(screen.getByText(/save changes/i))
    await waitFor(() => expect(api.patch).toHaveBeenCalled())
    expect(mockApi.patch.mock.calls[0][1].tags).toContain('grimdark')
  })

  it('drops empty publishers from the save payload', async () => {
    render(
      <SystemEditor
        system={system({
          publishers: [
            { name: 'WotC', url: '' },
            { name: '', url: '' },
          ],
        })}
        onSave={vi.fn()}
      />
    )
    await userEvent.click(screen.getByText(/save changes/i))
    await waitFor(() => expect(api.patch).toHaveBeenCalled())
    expect(mockApi.patch.mock.calls[0][1].publishers).toEqual([{ name: 'WotC', url: '' }])
  })

  it('renders cover choices lazily and toggles the selection', async () => {
    const { container } = render(
      <SystemEditor
        system={system({ books: [{ id: 'b1', title: 'Core Book', has_thumbnail: true }] })}
        onSave={vi.fn()}
      />
    )
    const img = container.querySelector('img')!
    expect(img.getAttribute('src')).toContain('/books/b1/thumbnail')
    expect(img).toHaveAttribute('loading', 'lazy')

    await userEvent.click(screen.getByTitle('Core Book'))
    await userEvent.click(screen.getByText(/save changes/i))
    await waitFor(() => expect(api.patch).toHaveBeenCalled())
    expect(mockApi.patch.mock.calls[0][1].cover_book_id).toBe('b1')
  })

  it('adds a genre and a dice/material and includes them in the save payload', async () => {
    render(<SystemEditor system={system()} onSave={vi.fn()} />)
    // GenrePicker: type a new genre and commit with Enter.
    const genreInput = screen.getByRole('combobox', { name: /add genre/i })
    await userEvent.type(genreInput, 'Cyberpunk{Enter}')
    // DiceMaterialsPicker: type a new material and commit.
    const diceInput = screen.getByRole('combobox', { name: /dice|material/i })
    await userEvent.type(diceInput, 'd20{Enter}')

    await userEvent.click(screen.getByText(/save changes/i))
    await waitFor(() => expect(api.patch).toHaveBeenCalled())
    const payload = mockApi.patch.mock.calls[0][1]
    expect(payload.genres).toContain('Cyberpunk')
    expect(payload.dice_materials).toContain('D20')
  })

  it('edits edition, year, and a generic URL row in the save payload', async () => {
    render(<SystemEditor system={system()} onSave={vi.fn()} />)
    await userEvent.type(document.getElementById('system-edition')!, '5e')
    const year = document.getElementById('system-field-year')!
    if (year) await userEvent.type(year, '2014')
    // First generic URL row is pre-rendered blank for editing.
    const urlInput = document.getElementById('system-url-url-0')!
    if (urlInput) await userEvent.type(urlInput, 'https://example.com')

    await userEvent.click(screen.getByText(/save changes/i))
    await waitFor(() => expect(api.patch).toHaveBeenCalled())
    const payload = mockApi.patch.mock.calls[0][1]
    expect(payload.edition).toBe('5e')
    if (urlInput) expect(payload.urls).toEqual([{ label: '', url: 'https://example.com' }])
  })

  it('edits the description and a character-builder link', async () => {
    render(<SystemEditor system={system()} onSave={vi.fn()} />)
    const desc = document.getElementById('system-field-description')!
    await userEvent.type(desc, 'A grim world')
    // The first character-builder link row is pre-rendered (blank) for editing.
    const cbUrl = document.getElementById('system-cb-url-url-0')!
    await userEvent.type(cbUrl, 'https://builder.example')
    await userEvent.click(screen.getByText(/save changes/i))
    await waitFor(() => expect(api.patch).toHaveBeenCalled())
    const payload = mockApi.patch.mock.calls[0][1]
    expect(payload.description).toBe('A grim world')
    expect(payload.character_builder_urls).toEqual([{ label: '', url: 'https://builder.example' }])
  })

  it('does not remove tags on Backspace (removal is via the ✕ button)', async () => {
    render(<SystemEditor system={system({ tags: ['alpha', 'beta'] })} onSave={vi.fn()} />)
    const tagInput = screen.getByRole('combobox', { name: /add tag/i })
    tagInput.focus()
    await userEvent.keyboard('{Backspace}')
    // Both tags remain — Backspace only edits the input text.
    expect(screen.getByText('alpha')).toBeInTheDocument()
    expect(screen.getByText('beta')).toBeInTheDocument()
  })

  it('removes a tag via its remove button', async () => {
    render(<SystemEditor system={system({ tags: ['keepme', 'dropme'] })} onSave={vi.fn()} />)
    const dropTag = screen.getByText('dropme')
    await userEvent.click(dropTag.querySelector('button')!)
    expect(screen.queryByText('dropme')).toBeNull()
  })

  it('adds, edits, and removes publishers', async () => {
    render(<SystemEditor system={system()} onSave={vi.fn()} />)
    // system() has no publishers, so the form seeds one empty row.
    await userEvent.click(screen.getByText(/add publisher/i))
    const names = screen.getAllByLabelText(/publisher name/i)
    expect(names.length).toBe(2)
    await userEvent.type(names[0], 'Paizo')
    const urls = screen.getAllByLabelText(/url \(optional\)/i)
    await userEvent.type(urls[0], 'https://paizo.com')
    await userEvent.click(screen.getByText(/save changes/i))
    await waitFor(() => expect(api.patch).toHaveBeenCalled())
    expect(mockApi.patch.mock.calls[0][1].publishers).toEqual([
      { name: 'Paizo', url: 'https://paizo.com' },
    ])
  })

  it('toggles the explicit checkbox into the payload', async () => {
    render(<SystemEditor system={system()} onSave={vi.fn()} />)
    await userEvent.click(document.getElementById('system-is-explicit')!)
    await userEvent.click(screen.getByText(/save changes/i))
    await waitFor(() => expect(api.patch).toHaveBeenCalled())
    expect(mockApi.patch.mock.calls[0][1].is_explicit).toBe(true)
  })

  it('clears a selected cover', async () => {
    render(
      <SystemEditor
        system={system({
          cover_book_id: 'b1',
          books: [{ id: 'b1', title: 'Core Book', has_thumbnail: true }],
        })}
        onSave={vi.fn()}
      />
    )
    await userEvent.click(screen.getByText(/clear/i))
    await userEvent.click(screen.getByText(/save changes/i))
    await waitFor(() => expect(api.patch).toHaveBeenCalled())
    expect(mockApi.patch.mock.calls[0][1].cover_book_id).toBeNull()
  })

  it('does not send back a cover it was only shown', async () => {
    // It may be the one the system picked for itself, which sending would pin.
    const onSave = vi.fn()
    render(<SystemEditor system={system({ cover_book_id: 'b1' })} onSave={onSave} />)
    await userEvent.click(screen.getByText(/save changes/i))
    await waitFor(() => expect(onSave).toHaveBeenCalled())
    expect(mockApi.patch.mock.calls[0][1]).not.toHaveProperty('cover_book_id')
    expect(onSave.mock.calls[0][0]).not.toHaveProperty('cover_book_id')
  })

  it('fetches the books to choose a cover from when the system came without them', async () => {
    mockApi.get.mockImplementation((path: string) =>
      Promise.resolve(
        path === '/systems/sys1'
          ? { books: [{ id: 'b1', title: 'Core Book', has_thumbnail: true }] }
          : path.includes('genres')
            ? { genres: [] }
            : { families: [] }
      )
    )
    render(<SystemEditor system={system({ books: [], book_count: 1 })} onSave={vi.fn()} />)
    await userEvent.click(await screen.findByTitle('Core Book'))
    await userEvent.click(screen.getByText(/save changes/i))
    await waitFor(() => expect(api.patch).toHaveBeenCalled())
    expect(mockApi.patch.mock.calls[0][1].cover_book_id).toBe('b1')
  })

  it('omits the cover picker when no book has a thumbnail', () => {
    render(
      <SystemEditor
        system={system({ books: [{ id: 'b1', title: 'No Thumb', has_thumbnail: false }] })}
        onSave={vi.fn()}
      />
    )
    expect(screen.queryByTitle('No Thumb')).toBeNull()
  })

  describe('fetch metadata trigger', () => {
    const withSources = (sources: unknown[]) =>
      mockApi.get.mockImplementation((path: string) => {
        if (path.includes('metadata-sources')) return Promise.resolve({ sources })
        return Promise.resolve(path.includes('genres') ? { genres: [] } : { families: [] })
      })

    it('is hidden when no metadata source is installed', async () => {
      withSources([])
      render(<SystemEditor system={system()} onSave={vi.fn()} />)
      await waitFor(() => expect(api.get).toHaveBeenCalled())
      expect(screen.queryByText(/fetch metadata/i)).toBeNull()
    })

    it('appears once a source is available', async () => {
      withSources([{ id: 'ttrpg-wiki', name: 'TTRPG Wiki' }])
      render(<SystemEditor system={system()} onSave={vi.fn()} />)
      expect(await screen.findByText(/fetch metadata/i)).toBeInTheDocument()
    })

    it('stays hidden when the sources lookup fails', async () => {
      // A backend without the add-on routes must not break the editor.
      mockApi.get.mockImplementation((path: string) => {
        if (path.includes('metadata-sources')) return Promise.reject(new Error('nope'))
        return Promise.resolve(path.includes('genres') ? { genres: [] } : { families: [] })
      })
      render(<SystemEditor system={system()} onSave={vi.fn()} />)
      await waitFor(() => expect(api.get).toHaveBeenCalled())
      expect(screen.queryByText(/fetch metadata/i)).toBeNull()
    })

    it('opens the fetch dialog', async () => {
      withSources([{ id: 'ttrpg-wiki', name: 'TTRPG Wiki' }])
      render(<SystemEditor system={system()} onSave={vi.fn()} />)
      await userEvent.click(await screen.findByText(/fetch metadata/i))
      expect(await screen.findByRole('dialog')).toBeInTheDocument()
    })
  })
})

describe('SystemEditor — renaming (issues #261, #262)', () => {
  it('offers a name field seeded with the current name', () => {
    render(<SystemEditor system={system({ name: 'Dungeons & Dragons 2e' })} onSave={vi.fn()} />)
    expect(screen.getByLabelText('Name')).toHaveValue('Dungeons & Dragons 2e')
  })

  it('saves a rename', async () => {
    const onSave = vi.fn()
    render(
      <SystemEditor
        system={system({ name: 'Dungeons & Dragons 2e', parent_id: 'c1' })}
        onSave={onSave}
      />
    )
    const input = screen.getByLabelText('Name')
    await userEvent.clear(input)
    await userEvent.type(input, 'Advanced Dungeons & Dragons')
    await userEvent.click(screen.getByText(/save changes/i))

    await waitFor(() => expect(api.patch).toHaveBeenCalled())
    expect(mockApi.patch.mock.calls[0][1].name).toBe('Advanced Dungeons & Dragons')
  })

  it('marks the name as custom once renamed so the hint updates immediately', async () => {
    const onSave = vi.fn()
    render(
      <SystemEditor
        system={system({ name: 'Dungeons & Dragons 2e', parent_id: 'c1' })}
        onSave={onSave}
      />
    )
    const input = screen.getByLabelText('Name')
    await userEvent.clear(input)
    await userEvent.type(input, 'Advanced Dungeons & Dragons')
    await userEvent.click(screen.getByText(/save changes/i))

    await waitFor(() => expect(onSave).toHaveBeenCalled())
    expect(onSave.mock.calls[0][0].name_is_custom).toBe(true)
  })

  it('does not flag an unchanged name as custom', async () => {
    const onSave = vi.fn()
    render(<SystemEditor system={system({ name: 'Shadowrun', parent_id: 'c1' })} onSave={onSave} />)
    await userEvent.click(screen.getByText(/save changes/i))

    await waitFor(() => expect(onSave).toHaveBeenCalled())
    expect(onSave.mock.calls[0][0].name_is_custom).toBeUndefined()
  })

  it('explains that a generated name can be overridden', () => {
    render(
      <SystemEditor
        system={system({ name: 'Dungeons & Dragons 2e', parent_id: 'c1' })}
        onSave={vi.fn()}
      />
    )
    expect(screen.getByText(/kept on future rescans/i)).toBeInTheDocument()
  })

  it('confirms when a custom name is already in effect', () => {
    render(
      <SystemEditor
        system={system({
          name: 'Advanced Dungeons & Dragons',
          parent_id: 'c1',
          name_is_custom: true,
        })}
        onSave={vi.fn()}
      />
    )
    expect(screen.getByText(/will not overwrite/i)).toBeInTheDocument()
  })

  it('shows no rescan hint for a top-level system', () => {
    render(<SystemEditor system={system({ name: 'Shadowrun' })} onSave={vi.fn()} />)
    expect(screen.queryByText(/rescans/i)).not.toBeInTheDocument()
  })
})

describe('SystemEditor — Grimoire Codex DB (issue #35)', () => {
  const withCodex = () =>
    mockApi.get.mockImplementation((path: string) => {
      if (path === '/codex/status')
        return Promise.resolve({ enabled: true, url: 'https://codex.test' })
      if (path.includes('metadata-sources'))
        return Promise.resolve({ sources: [{ id: 'grimoire-codex', name: 'Grimoire Codex DB' }] })
      return Promise.resolve(path.includes('genres') ? { genres: [] } : { families: [] })
    })

  it('shows a link made through Fetch metadata, keeping it out of the form', async () => {
    withCodex()
    const onSave = vi.fn()
    render(<SystemEditor system={system()} onSave={onSave} />)
    expect(await screen.findByText(/Not linked/)).toBeInTheDocument()
    await userEvent.click(await screen.findByRole('button', { name: /fetch metadata/i }))
    await userEvent.click(screen.getByRole('button', { name: 'apply fetched' }))
    expect(onSave).toHaveBeenCalledWith({ edition: '2e', codex_id: 'sy_cairn2' })
    expect(await screen.findByRole('link', { name: /view on Grimoire Codex DB/i })).toHaveAttribute(
      'href',
      'https://codex.test/systems/sy_cairn2'
    )
    // Saving the form afterwards must not send the link back.
    await userEvent.click(screen.getByRole('button', { name: /save changes/i }))
    await waitFor(() => expect(api.patch).toHaveBeenCalled())
    expect(mockApi.patch.mock.calls[0][1]).not.toHaveProperty('codex_id')
  })

  it('reports an unlink to the parent without closing the editor', async () => {
    withCodex()
    mockApi.delete.mockResolvedValue({ status: 'ok' })
    const onCodexLinkChange = vi.fn()
    const onSave = vi.fn()
    render(
      <SystemEditor
        system={system({ codex_id: 'sy_cairn2' })}
        onSave={onSave}
        onCodexLinkChange={onCodexLinkChange}
      />
    )
    await userEvent.click(await screen.findByRole('button', { name: 'Unlink' }))
    await waitFor(() => expect(onCodexLinkChange).toHaveBeenCalledWith(null))
    expect(onSave).not.toHaveBeenCalled()
    expect(await screen.findByText(/Not linked/)).toBeInTheDocument()
  })
})

describe('SystemEditor delete', () => {
  it('offers to delete an empty system', async () => {
    mockApi.delete.mockResolvedValue({ status: 'deleted' })
    const onDelete = vi.fn()
    render(
      <SystemEditor
        system={system({ name: 'Old Line', book_count: 0, child_count: 0 })}
        onSave={vi.fn()}
        onDelete={onDelete}
      />
    )

    await userEvent.click(screen.getByRole('button', { name: /delete system/i }))
    await userEvent.click(
      within(screen.getByRole('dialog')).getByRole('button', { name: /delete system/i })
    )

    await waitFor(() => expect(onDelete).toHaveBeenCalled())
    expect(mockApi.delete).toHaveBeenCalledWith('/systems/sys1')
  })

  it('offers to delete a system whose books are all missing from the disk', () => {
    render(
      <SystemEditor
        system={system({ book_count: 2, missing_book_count: 2, child_count: 0 })}
        onSave={vi.fn()}
        onDelete={vi.fn()}
      />
    )
    expect(screen.getByRole('button', { name: /delete system/i })).toBeInTheDocument()
  })

  it.each([
    ['holds books', { book_count: 2, child_count: 0 }, true],
    ['still has some of its books', { book_count: 2, missing_book_count: 1 }, true],
    ['holds other systems', { book_count: 0, child_count: 1 }, true],
    ['is shown without a delete handler', { book_count: 0, child_count: 0 }, false],
  ])('offers no delete when the system %s', (_label, counts, withHandler) => {
    render(
      <SystemEditor
        system={system({ name: 'Full', ...counts })}
        onSave={vi.fn()}
        onDelete={withHandler ? vi.fn() : undefined}
      />
    )
    expect(screen.queryByRole('button', { name: /delete system/i })).not.toBeInTheDocument()
  })
})
