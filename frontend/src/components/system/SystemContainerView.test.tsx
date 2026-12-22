import { describe, it, expect, vi, beforeEach } from 'vitest'
import { fireEvent, render as rtlRender, screen, waitFor } from '@testing-library/react'
import type { RenderOptions } from '@testing-library/react'
import type { ReactElement } from 'react'
import type { Mock } from 'vitest'
import { MemoryRouter } from 'react-router-dom'
import userEvent from '@testing-library/user-event'
import SystemContainerView from './SystemContainerView'
import type { SystemContainerViewProps } from './SystemContainerView'
import { bulk as bulkApi } from '../../api'
import type { Schema } from '../../api'
import api from '../../api'

// SystemCard renders CardLink (<Link>) so every render needs a Router.
const render = (ui: ReactElement, opts?: RenderOptions) =>
  rtlRender(<MemoryRouter>{ui}</MemoryRouter>, opts)

vi.mock('react-i18next', () => ({
  useTranslation: () => ({
    t: (k: string, o: { count: number }) => {
      if (k === 'systemContainer.subtitle') return `${o.count} systems in this collection`
      if (k === 'library.bookCount') return `${o.count} books`
      return k
    },
  }),
}))

vi.mock('../../api', () => ({
  default: {
    get: vi.fn(() => Promise.resolve({ filters: [] })),
    post: vi.fn(() => Promise.resolve({ id: 'p1', collection: 'systems', target: 'container-1' })),
    upload: vi.fn(),
    delete: vi.fn(),
  },
  bulk: { addTags: vi.fn() },
  tags: { list: vi.fn(() => Promise.resolve({ tags: [] })) },
  mediaUrl: (p: string) => p,
  // The cover is set through the shared image picker (issue #286).
  imageSources: {
    setSystemCover: vi.fn(),
    search: vi.fn(() => Promise.resolve([])),
    thumbUrl: (type: string, id: string) => `/api/${type}s/${id}/thumbnail`,
  },
}))

vi.mock('../FavoriteButton', () => ({ default: () => null }))

vi.mock('../BulkEditModal', () => ({
  default: ({ items }: { items: { id: string }[] }) => (
    <div role="dialog">{items.map((i) => i.id).join(',')}</div>
  ),
}))

const mockIsFavorite: Mock = vi.fn(() => false)
vi.mock('../../context/FavoritesContext', () => ({
  useFavorites: () => ({ isFavorite: mockIsFavorite }),
}))
vi.mock('../LazyImg', () => ({ default: () => null }))

const child = (over: Record<string, unknown> = {}) =>
  ({
    id: 'c1',
    name: 'Honey Heist',
    book_count: 1,
    ...over,
  }) as unknown as Schema<'SystemSummary'>

const makeContainer = (over: Record<string, unknown> = {}) =>
  ({
    id: 'container-1',
    name: 'one-page-rpgs',
    is_one_page: true,
    container_kind: 'one-page',
    book_count: 0,
    children: [child()],
    ...over,
  }) as unknown as Schema<'SystemDetail'>

// Props these tests leave out; the view renders without them.
const unset = {} as Pick<
  SystemContainerViewProps,
  'viewMode' | 'onCycleViewMode' | 'onChildrenChange'
>

// The select-mode toggle covering the card that shows `name`. The t mock
// returns keys, so every card's toggle has the same name; find it by card.
function selectButtonFor(name: string): HTMLElement {
  let el: HTMLElement | null = screen.getByText(name)
  while (el && !el.querySelector('button[aria-pressed]')) el = el.parentElement
  return el!.querySelector('button[aria-pressed]') as HTMLElement
}

describe('SystemContainerView', () => {
  it("offers an Armory container the Armory's saved filters", () => {
    render(
      <SystemContainerView
        {...unset}
        system={makeContainer({ game_type: 'wargame' })}
        onBack={vi.fn()}
      />
    )
    expect(api.get).toHaveBeenCalledWith('/saved-filters?scope=armory-systems')
  })

  it("offers a Library container the Library's saved filters", () => {
    render(<SystemContainerView {...unset} system={makeContainer()} onBack={vi.fn()} />)
    expect(api.get).toHaveBeenCalledWith('/saved-filters?scope=systems')
  })

  it('prettifies the container name in the heading', () => {
    render(<SystemContainerView {...unset} system={makeContainer()} onBack={vi.fn()} />)
    expect(screen.getByRole('heading', { name: 'One Page RPGs' })).toBeInTheDocument()
  })

  it('renders each child system as a card', () => {
    render(
      <SystemContainerView
        {...unset}
        system={makeContainer({
          children: [child(), child({ id: 'c2', name: 'Lasers And Feelings' })],
        })}
        onBack={vi.fn()}
      />
    )
    expect(screen.getByText('Honey Heist')).toBeInTheDocument()
    expect(screen.getByText('Lasers And Feelings')).toBeInTheDocument()
  })

  it('each child card is a real link to the child system route', () => {
    render(<SystemContainerView {...unset} system={makeContainer()} onBack={vi.fn()} />)
    // Child cards use CardLink; navigation is native — no onOpenChild callback needed.
    const link = screen.getByRole('link', { name: /Honey Heist/ })
    expect(link).toHaveAttribute('href', '/library/system/c1')
  })

  it('summarises how many systems the collection holds', () => {
    render(<SystemContainerView {...unset} system={makeContainer()} onBack={vi.fn()} />)
    expect(screen.getByText('1 systems in this collection')).toBeInTheDocument()
  })

  it("renders the container's own books under its systems", () => {
    render(
      <SystemContainerView
        {...unset}
        system={makeContainer()}
        onBack={vi.fn()}
        books={<h2 id="container-books-heading">Shared shelf</h2>}
      />
    )
    expect(screen.getByRole('region', { name: 'Shared shelf' })).toBeInTheDocument()
  })

  it('has no book section when the container holds no books', () => {
    render(<SystemContainerView {...unset} system={makeContainer()} onBack={vi.fn()} />)
    expect(screen.queryByRole('region')).not.toBeInTheDocument()
  })

  it('prefers the container description over the generated summary', () => {
    render(
      <SystemContainerView
        {...unset}
        system={makeContainer({ description: 'My tiny games shelf.' })}
        onBack={vi.fn()}
      />
    )
    expect(screen.getByText('My tiny games shelf.')).toBeInTheDocument()
  })

  it('goes back to the library', async () => {
    const onBack = vi.fn()
    render(<SystemContainerView {...unset} system={makeContainer()} onBack={onBack} />)
    await userEvent.click(screen.getByText('systemDetail.backToLibrary'))
    expect(onBack).toHaveBeenCalled()
  })

  it('labels the back button with the given target', () => {
    render(
      <SystemContainerView
        {...unset}
        system={makeContainer()}
        backLabel="Back to Dungeons & Dragons"
        onBack={vi.fn()}
      />
    )
    expect(screen.getByText('Back to Dungeons & Dragons')).toBeInTheDocument()
    expect(screen.queryByText('systemDetail.backToLibrary')).not.toBeInTheDocument()
  })

  it('shows an empty state when the container has no children', () => {
    render(
      <SystemContainerView {...unset} system={makeContainer({ children: [] })} onBack={vi.fn()} />
    )
    expect(screen.getByText('systemContainer.empty')).toBeInTheDocument()
  })

  it('renders parent-system containers with their real name', () => {
    render(
      <SystemContainerView
        {...unset}
        system={makeContainer({
          name: 'Dungeons & Dragons',
          is_one_page: false,
          container_kind: 'parent',
          children: [child({ id: 'e1', name: 'Dungeons & Dragons 5e' })],
        })}
        onBack={vi.fn()}
      />
    )
    expect(screen.getByRole('heading', { name: 'Dungeons & Dragons' })).toBeInTheDocument()
    expect(screen.getByText('Dungeons & Dragons 5e')).toBeInTheDocument()
  })

  // Issue #500: a container gets the main library's toolbar for its children.
  describe('toolbar', () => {
    beforeEach(() => {
      sessionStorage.clear()
      mockIsFavorite.mockReturnValue(false)
    })

    const twoChildren = () =>
      makeContainer({
        children: [
          child({ id: 'c1', name: 'Honey Heist', tags: ['heist'] }),
          child({ id: 'c2', name: 'Lasers And Feelings', tags: [] }),
        ],
      })

    it('shows sort, filters and the view toggle', () => {
      const onCycle = vi.fn()
      render(
        <SystemContainerView
          {...unset}
          system={twoChildren()}
          viewMode="card"
          onCycleViewMode={onCycle}
          onBack={vi.fn()}
        />
      )
      expect(screen.getByLabelText('sortFilter.sort')).toBeInTheDocument()
      expect(screen.getByLabelText('sortFilter.filters')).toBeInTheDocument()
    })

    it('has no toolbar for an empty container', () => {
      render(
        <SystemContainerView {...unset} system={makeContainer({ children: [] })} onBack={vi.fn()} />
      )
      expect(screen.queryByLabelText('sortFilter.filters')).not.toBeInTheDocument()
    })

    it('searches the children by name', async () => {
      render(<SystemContainerView {...unset} system={twoChildren()} onBack={vi.fn()} />)
      await userEvent.click(screen.getByLabelText('sortFilter.filters'))
      await userEvent.type(screen.getByLabelText('sortFilter.searchLabel'), 'laser')
      expect(screen.queryByText('Honey Heist')).not.toBeInTheDocument()
      expect(screen.getByText('Lasers And Feelings')).toBeInTheDocument()
    })

    it('sorts the children', async () => {
      render(<SystemContainerView {...unset} system={twoChildren()} onBack={vi.fn()} />)
      const names = () =>
        screen
          .getAllByRole('link')
          .map((a) => a.getAttribute('href'))
          .filter((h) => h!.startsWith('/library/system/'))
          .map((h) => h!.split('/').pop())
      expect(names()).toEqual(['c1', 'c2'])
      await userEvent.click(screen.getByTitle('sortFilter.ascending'))
      expect(names()).toEqual(['c2', 'c1'])
    })

    it('says so when the filters match no children', async () => {
      render(<SystemContainerView {...unset} system={twoChildren()} onBack={vi.fn()} />)
      await userEvent.click(screen.getByLabelText('sortFilter.filters'))
      await userEvent.type(screen.getByLabelText('sortFilter.searchLabel'), 'zzz')
      expect(screen.getByText('systemContainer.noMatch')).toBeInTheDocument()
    })

    it('only offers multi-select to editors', () => {
      render(<SystemContainerView {...unset} system={twoChildren()} onBack={vi.fn()} />)
      expect(screen.queryByText('common.select')).not.toBeInTheDocument()
    })

    // Issue #446: the container's book shelf has a select mode of its own, and
    // only one of the two may be on, or two action bars stack at the bottom.
    it('leaves select mode when the book shelf below enters its own', async () => {
      const onSelectingChange = vi.fn()
      const { rerender } = render(
        <SystemContainerView
          {...unset}
          system={twoChildren()}
          canEdit
          onBack={vi.fn()}
          onSelectingChange={onSelectingChange}
        />
      )
      await userEvent.click(screen.getByText('common.select'))
      expect(onSelectingChange).toHaveBeenLastCalledWith(true)
      expect(screen.getByText('bulk.addTags')).toBeInTheDocument()

      rerender(
        <MemoryRouter>
          <SystemContainerView
            {...unset}
            system={twoChildren()}
            canEdit
            onBack={vi.fn()}
            onSelectingChange={onSelectingChange}
            booksSelecting
          />
        </MemoryRouter>
      )
      await waitFor(() => expect(screen.queryByText('bulk.addTags')).not.toBeInTheDocument())
      expect(onSelectingChange).toHaveBeenLastCalledWith(false)
    })

    it('bulk tags the selected children and patches them in place', async () => {
      ;(bulkApi.addTags as unknown as Mock).mockResolvedValue({ tags: { c2: ['tiny'] } })
      const onChildrenChange = vi.fn()
      render(
        <SystemContainerView
          {...unset}
          system={twoChildren()}
          canEdit
          onBack={vi.fn()}
          onChildrenChange={onChildrenChange}
        />
      )
      await userEvent.click(screen.getByText('common.select'))
      await userEvent.click(selectButtonFor('Lasers And Feelings'))
      await userEvent.type(screen.getByLabelText('bulk.tagsPlaceholder'), 'tiny')
      await userEvent.click(screen.getByText('bulk.addTags'))

      await waitFor(() => expect(bulkApi.addTags).toHaveBeenCalledWith('system', ['c2'], ['tiny']))
      const update = onChildrenChange.mock.calls[0][0]
      expect(
        update(twoChildren().children).find((c: { id: string }) => c.id === 'c2').tags
      ).toEqual(['tiny'])
    })

    it('opens bulk edit for the selection and leaves nested containers out', async () => {
      render(
        <SystemContainerView
          {...unset}
          system={makeContainer({
            children: [
              child({ id: 'c1', name: 'Alpha' }),
              child({ id: 'n1', name: 'Nested', container_kind: 'generic' }),
              child({ id: 'c2', name: 'Beta' }),
            ],
          })}
          canEdit
          onBack={vi.fn()}
          onChildrenChange={vi.fn()}
        />
      )
      await userEvent.click(screen.getByText('common.select'))
      await userEvent.click(selectButtonFor('Alpha'))
      // Hold Shift through the click: user-event has no shiftKey click option.
      const user = userEvent.setup()
      await user.keyboard('{Shift>}')
      await user.click(selectButtonFor('Beta'))
      await user.keyboard('{/Shift}')
      await userEvent.click(screen.getByText('bulk.edit'))
      // Both ordinary children, and only those two: the range skips the nested one.
      expect(screen.getByRole('dialog')).toHaveTextContent('c1,c2')
    })
  })

  describe('cover art', () => {
    it('shows the container cover when it has one', () => {
      render(
        <SystemContainerView
          {...unset}
          system={makeContainer({ has_cover: true })}
          onBack={vi.fn()}
        />
      )
      const img = document.querySelector('img')
      expect(img).toHaveAttribute('src', '/systems/container-1/cover')
    })

    it('renders no cover image when the container has none', () => {
      render(<SystemContainerView {...unset} system={makeContainer()} onBack={vi.fn()} />)
      expect(document.querySelector('img')).toBeNull()
    })

    it('hides the cover control from non-editors', () => {
      render(<SystemContainerView {...unset} system={makeContainer()} onBack={vi.fn()} />)
      expect(screen.queryByText('systemEditor.uploadCover')).not.toBeInTheDocument()
    })

    it('lets an editor open the cover picker', async () => {
      render(<SystemContainerView {...unset} system={makeContainer()} canEdit onBack={vi.fn()} />)
      // The container view reveals CoverUpload, whose button opens the picker.
      await userEvent.click(screen.getByTitle('systemEditor.uploadCover'))
      await userEvent.click(screen.getByText('systemEditor.chooseImage'))
      // It opens on the library's book covers (issue #891); upload is a click away.
      expect(screen.getByRole('dialog')).toBeInTheDocument()
      await userEvent.click(screen.getByText('imagePicker.mode.upload'))
      expect(screen.getByTestId('image-picker-input')).toBeInTheDocument()
    })
  })

  it('pins the collection', async () => {
    render(<SystemContainerView {...unset} system={makeContainer()} onBack={vi.fn()} />)
    const pin = screen.getByRole('button', { name: 'pins.pin' })
    fireEvent.click(pin)
    await waitFor(() => expect(pin).toHaveAttribute('aria-pressed', 'true'))
  })

  it('letters a large collection and indexes it', () => {
    const children = Array.from({ length: 32 }, (_, i) =>
      child({ id: `c${i}`, name: `${'ABCD'[i % 4]}child ${String(i).padStart(2, '0')}` })
    )
    render(<SystemContainerView {...unset} system={makeContainer({ children })} onBack={vi.fn()} />)
    expect(screen.getByRole('navigation', { name: 'thumbIndex.jumpSystems' })).toBeInTheDocument()
    // One grid with an anchor per letter, not a heading per letter.
    expect(screen.queryAllByRole('heading', { level: 2 })).toHaveLength(0)
    expect(
      [...document.querySelectorAll<HTMLElement>('[data-index-key]')].map((a) => a.dataset.indexKey)
    ).toEqual(['A', 'B', 'C', 'D'])
  })
})
