import { useState, type ComponentProps } from 'react'
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import TextBookViewer, { MAX_MARKDOWN_CHARS } from './TextBookViewer'
import api from '../../api'
import { useFavorites } from '../../context/FavoritesContext'
import useIsMobile from '../../hooks/useIsMobile'
import type { Schema } from '../../api'

vi.mock('react-i18next', () => ({ useTranslation: () => ({ t: (k: string) => k }) }))

const navigate = vi.fn()
vi.mock('react-router-dom', async () => {
  const actual = await vi.importActual('react-router-dom')
  return { ...actual, useNavigate: () => navigate }
})

vi.mock('../../api', () => ({
  default: { get: vi.fn() },
  mediaUrl: vi.fn((p: string) => `/api${p}`),
}))

vi.mock('../../context/FavoritesContext', () => ({ useFavorites: vi.fn() }))

vi.mock('../../hooks/useIsMobile', () => ({ default: vi.fn(() => false) }))

vi.mock('../Spinner', () => ({ default: () => <div data-testid="spinner" /> }))

const toggleFavorite = vi.fn()
const onJump = vi.fn()

// Stands in for the reader, which keeps the page.
function Reader({
  startPage = 1,
  ...props
}: Omit<ComponentProps<typeof TextBookViewer>, 'page' | 'onPageChange' | 'onJumpToPage'> & {
  startPage?: number
}) {
  const [page, setPage] = useState(startPage)
  return (
    <TextBookViewer
      {...props}
      page={page}
      onPageChange={setPage}
      onJumpToPage={(p) => {
        onJump(p)
        setPage(p)
      }}
    />
  )
}

function setup({
  favorite = false,
  book,
  ...props
}: {
  favorite?: boolean
  book?: Record<string, unknown>
  backPath?: string
  startPage?: number
} = {}) {
  vi.mocked(useFavorites).mockReturnValue({
    isFavorite: () => favorite,
    toggleFavorite,
  } as unknown as ReturnType<typeof useFavorites>)
  const merged = {
    title: 'Homebrew Notes',
    filename: 'notes.md',
    page_count: 3,
    mime_type: 'text/markdown',
    ...book,
  } as unknown as Schema<'BookDetail'>
  return render(
    <MemoryRouter>
      <Reader book={merged} bookId="b1" {...props} />
    </MemoryRouter>
  )
}

describe('TextBookViewer', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    vi.mocked(useIsMobile).mockReturnValue(false)
    vi.mocked(api.get).mockResolvedValue({ text: 'Page one text', toc: [] })
  })

  it('fetches and renders the first page of text', async () => {
    setup()
    await waitFor(() => expect(screen.getByText('Page one text')).toBeInTheDocument())
    expect(api.get).toHaveBeenCalledWith('/books/b1/page/1/text')
  })

  it('draws a Markdown file as Markdown', async () => {
    vi.mocked(api.get).mockResolvedValue({ text: '## Fireball', toc: [] })
    setup()
    expect(await screen.findByRole('heading', { name: 'Fireball' })).toBeInTheDocument()
  })

  it('shows a page too long to draw as Markdown as written', async () => {
    vi.mocked(api.get).mockResolvedValue({ text: '# ' + 'a'.repeat(MAX_MARKDOWN_CHARS), toc: [] })
    setup()
    expect((await screen.findByText(/^# aaa/)).tagName).toBe('PRE')
  })

  it.each(['text/plain', 'application/rtf'])('shows a %s file as written', async (mime_type) => {
    vi.mocked(api.get).mockResolvedValue({ text: '## Fireball', toc: [] })
    setup({ book: { mime_type } })
    expect((await screen.findByText('## Fireball')).tagName).toBe('PRE')
  })

  it('links the system ahead of the title', async () => {
    setup({ book: { game_system: { id: 'sys-1', name: 'Homebrew', slug: 'homebrew' } } })
    expect(screen.getByRole('link', { name: 'Homebrew' })).toHaveAttribute(
      'href',
      '/library/system/sys-1'
    )
    await waitFor(() => expect(screen.getByText('Page one text')).toBeInTheDocument())
  })

  it('shows a spinner until the text arrives', async () => {
    let resolve: (value: unknown) => void = () => {}
    vi.mocked(api.get).mockReturnValue(new Promise((r) => (resolve = r)))
    setup()
    expect(screen.getByTestId('spinner')).toBeInTheDocument()
    resolve({ text: 'Loaded', toc: [] })
    await waitFor(() => expect(screen.getByText('Loaded')).toBeInTheDocument())
  })

  it('pages forward and fetches the next page', async () => {
    setup()
    await waitFor(() => expect(screen.getByText('Page one text')).toBeInTheDocument())
    vi.mocked(api.get).mockResolvedValue({ text: 'Page two text', toc: [] })

    await userEvent.click(screen.getByLabelText('reader.nextPage'))
    await waitFor(() => expect(api.get).toHaveBeenCalledWith('/books/b1/page/2/text'))
    expect(screen.getByText('2 / 3')).toBeInTheDocument()
  })

  it('opens on the page it is given', async () => {
    setup({ startPage: 2 })
    expect(await screen.findByText('Page one text')).toBeInTheDocument()
    expect(api.get).not.toHaveBeenCalledWith('/books/b1/page/1/text')
    expect(api.get).toHaveBeenCalledWith('/books/b1/page/2/text')
    expect(screen.getByText('2 / 3')).toBeInTheDocument()
  })

  it('leaves a modified arrow key to the browser', async () => {
    setup()
    await screen.findByText('Page one text')
    await userEvent.keyboard('{Alt>}{ArrowRight}{/Alt}')
    expect(screen.getByText('1 / 3')).toBeInTheDocument()
    await userEvent.keyboard('{ArrowRight}')
    expect(screen.getByText('2 / 3')).toBeInTheDocument()
  })

  it('does not page past the last page', async () => {
    setup({ book: { page_count: 1 } })
    await waitFor(() => expect(screen.getByText('Page one text')).toBeInTheDocument())
    // A single-page document shows no pager at all.
    expect(screen.queryByLabelText('reader.nextPage')).not.toBeInTheDocument()
  })

  it('disables the previous button on page one', async () => {
    setup()
    await waitFor(() => expect(screen.getByText('Page one text')).toBeInTheDocument())
    expect(screen.getByLabelText('reader.previousPage')).toBeDisabled()
  })

  it('shows a fallback message when the text cannot be loaded', async () => {
    vi.mocked(api.get).mockRejectedValue(new Error('nope'))
    setup()
    await waitFor(() => expect(screen.getByText('reader.textUnavailable')).toBeInTheDocument())
  })

  it('navigates back to the provided path', async () => {
    setup({ backPath: '/system/x' })
    await userEvent.click(screen.getByLabelText('reader.back'))
    expect(navigate).toHaveBeenCalledWith('/system/x')
  })

  it('falls back to history when no back path is given', async () => {
    setup()
    await userEvent.click(screen.getByLabelText('reader.back'))
    expect(navigate).toHaveBeenCalledWith(-1)
  })

  it('toggles favourite state', async () => {
    setup()
    await userEvent.click(screen.getByLabelText('reader.addToFavorites'))
    expect(toggleFavorite).toHaveBeenCalledWith('book', 'b1')
  })

  it('says so when the favourite fails to toggle', async () => {
    toggleFavorite.mockRejectedValueOnce(new Error('Favourite failed'))
    setup()
    await userEvent.click(screen.getByLabelText('reader.addToFavorites'))
    expect(await screen.findByRole('alert')).toHaveTextContent('Favourite failed')
    expect(screen.getByLabelText('reader.addToFavorites')).toBeInTheDocument()
  })

  it('offers a download link for the original file', async () => {
    setup()
    const link = screen.getByLabelText('reader.downloadFile')
    expect(link).toHaveAttribute('href', '/api/books/b1/file')
    expect(link).toHaveAttribute('download', 'notes.md')
  })

  it('pages with the arrow keys', async () => {
    setup()
    await waitFor(() => expect(screen.getByText('Page one text')).toBeInTheDocument())
    await userEvent.keyboard('{ArrowRight}')
    await waitFor(() => expect(screen.getByText('2 / 3')).toBeInTheDocument())
    await userEvent.keyboard('{ArrowLeft}')
    await waitFor(() => expect(screen.getByText('1 / 3')).toBeInTheDocument())
  })

  it('treats a missing page_count as a single page', async () => {
    setup({ book: { page_count: undefined } })
    await waitFor(() => expect(screen.getByText('Page one text')).toBeInTheDocument())
    expect(screen.queryByLabelText('reader.nextPage')).not.toBeInTheDocument()
  })

  describe('contents', () => {
    const entry = (title: string, page: number, position: number) => ({
      title,
      page,
      position,
      level: 2,
      children: [],
    })
    const pages: Record<string, string> = {
      '/books/b1/page/1/text': '## Doom\n\n## Omens\n\n## Omens',
      '/books/b1/page/2/text': '## ![Heroes](h.png)\n\n## *Skills*',
    }
    const scrolledTo = vi.fn()

    beforeEach(() => {
      Element.prototype.scrollIntoView = function (this: Element) {
        scrolledTo(this)
      }
      vi.mocked(api.get).mockImplementation((url: string) =>
        Promise.resolve(
          url.endsWith('/toc')
            ? {
                toc: [
                  entry('Doom', 1, 0),
                  entry('Omens', 1, 2),
                  entry('Heroes', 2, 0),
                  entry('Skills', 2, 1),
                ],
              }
            : { text: pages[url] }
        )
      )
    })

    it('goes to a heading on this page, telling repeats apart', async () => {
      setup()
      await screen.findByRole('heading', { name: 'Doom' })
      await userEvent.click(await screen.findByRole('button', { name: 'reader.contents' }))
      await userEvent.click(screen.getByRole('button', { name: 'Omens' }))
      expect(scrolledTo).toHaveBeenCalledTimes(1)
      expect(scrolledTo).toHaveBeenCalledWith(screen.getAllByRole('heading', { name: 'Omens' })[1])
      expect(onJump).not.toHaveBeenCalled()
    })

    it('turns to the page of a heading, then to the heading', async () => {
      setup()
      await userEvent.click(await screen.findByRole('button', { name: 'reader.contents' }))
      await userEvent.click(screen.getByRole('button', { name: 'Skills' }))
      expect(onJump).toHaveBeenCalledWith(2)
      const heading = await screen.findByRole('heading', { name: 'Skills' })
      await waitFor(() => expect(scrolledTo).toHaveBeenCalledWith(heading))
      expect(scrolledTo).toHaveBeenCalledTimes(1)
      expect(screen.getByTestId('reader-sidebar')).toBeInTheDocument()
    })

    it('finds a heading that is a picture by its description', async () => {
      setup({ startPage: 2 })
      const heading = await screen.findByRole('heading', { name: 'Heroes' })
      await userEvent.click(await screen.findByRole('button', { name: 'reader.contents' }))
      await userEvent.click(screen.getByRole('button', { name: 'Heroes' }))
      expect(scrolledTo).toHaveBeenCalledWith(heading)
    })

    it('opens with T, and closes with Escape or its own button', async () => {
      setup()
      await screen.findByRole('button', { name: 'reader.contents' })
      await userEvent.keyboard('t')
      expect(screen.getByTestId('reader-sidebar')).toBeInTheDocument()
      await userEvent.keyboard('{Escape}')
      expect(screen.queryByTestId('reader-sidebar')).not.toBeInTheDocument()
      await userEvent.keyboard('t')
      await userEvent.click(screen.getByRole('button', { name: 'toc.closeToc' }))
      expect(screen.queryByTestId('reader-sidebar')).not.toBeInTheDocument()
    })

    it('covers the page on a phone, and gives way to the heading picked', async () => {
      vi.mocked(useIsMobile).mockReturnValue(true)
      setup()
      await userEvent.click(await screen.findByRole('button', { name: 'reader.contents' }))
      await userEvent.click(screen.getByRole('button', { name: 'Skills' }))
      expect(screen.queryByTestId('reader-sidebar')).not.toBeInTheDocument()
      expect(await screen.findByRole('heading', { name: 'Skills' })).toBeInTheDocument()
    })

    it('has no contents button without headings, or for other text', async () => {
      vi.mocked(api.get).mockImplementation((url: string) =>
        url.endsWith('/toc') ? Promise.reject(new Error('nope')) : Promise.resolve({ text: 'Hi' })
      )
      const { unmount } = setup()
      expect(await screen.findByText('Hi')).toBeInTheDocument()
      expect(screen.queryByRole('button', { name: 'reader.contents' })).not.toBeInTheDocument()
      unmount()

      vi.mocked(api.get).mockClear()
      setup({ book: { mime_type: 'text/plain' } })
      expect(await screen.findByText('Hi')).toBeInTheDocument()
      expect(api.get).not.toHaveBeenCalledWith('/books/b1/toc')
    })
  })
})
