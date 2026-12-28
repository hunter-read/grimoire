import { describe, it, expect, vi, beforeEach, type Mock } from 'vitest'
import { act, cleanup, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { flushSync } from 'react-dom'
import { RouterProvider, createMemoryRouter } from 'react-router-dom'
import ReaderView from './ReaderView'
import api from '../api'
import { saveBookPrefs } from '../hooks/useBookPrefs'

// The browser's own Back and Forward, against a real router.

vi.mock('../api', () => ({
  default: { get: vi.fn(), post: vi.fn(), delete: vi.fn() },
  mediaUrl: (path: string) => `/media${path}`,
  bookPageUrl: (bookId: string, page: number) => `/media/books/${bookId}/page/${page}`,
}))
vi.mock('../context/FavoritesContext', () => ({
  useFavorites: () => ({ isFavorite: () => false, toggleFavorite: vi.fn() }),
}))
vi.mock('../context/AuthContext', () => ({ useAuth: () => null }))
vi.mock('../components/campaigns/AddToCampaignButton', () => ({ default: () => null }))
vi.mock('../hooks/useIsMobile', () => ({ default: () => false }))

const PDF = {
  id: 'b1',
  title: 'Test Book',
  filename: 'test.pdf',
  page_count: 100,
  mime_type: 'application/pdf',
  tags: [],
}
const TOC = [
  { title: 'Chapter 1', page: 1, level: 1, position: 0, children: [] },
  { title: 'Chapter 5', page: 81, level: 1, position: 0, children: [] },
  { title: 'Chapter 6', page: 90, level: 1, position: 0, children: [] },
]

function open(search = '', { book = PDF, state = null as unknown } = {}) {
  ;(vi.mocked(api.get) as unknown as Mock).mockImplementation((url: string) => {
    if (url.endsWith('/toc')) return Promise.resolve({ toc: TOC })
    if (url.endsWith('/bookmarks')) return Promise.resolve([])
    if (url.endsWith('/text')) return Promise.resolve({ text: `Text of ${url}` })
    if (url.endsWith('/words')) return Promise.resolve(null)
    return Promise.resolve(book)
  })
  const router = createMemoryRouter(
    [
      { path: '/library', element: <p>Library</p> },
      { path: '/library/book/:bookId', element: <ReaderView /> },
    ],
    { initialEntries: ['/library', { pathname: '/library/book/b1', search, state }] }
  )
  render(<RouterProvider router={router} />)
  return router
}

const go = (router: ReturnType<typeof open>, delta: number) => act(() => router.navigate(delta))
const jump = async (title: string) => {
  const sidebar = screen.queryByTestId('reader-sidebar')
  if (!sidebar) await userEvent.click(await screen.findByRole('button', { name: 'Contents' }))
  await userEvent.click(await screen.findByRole('button', { name: title }))
}
const pageBox = () => screen.findByRole<HTMLInputElement>('textbox', { name: /page/i })
const expectPage = async (page: number) => {
  const box = await pageBox()
  await waitFor(() => expect(box.value).toBe(String(page)))
}

describe('ReaderView and the browser history', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    localStorage.clear()
  })

  it('goes back through the pages jumped from, and forward again', async () => {
    const router = open('?page=3')
    await expectPage(3)
    await jump('Chapter 5')
    await expectPage(81)
    await jump('Chapter 6')
    await expectPage(90)

    await go(router, -1)
    await expectPage(81)
    await go(router, -1)
    await expectPage(3)
    expect(router.state.location.search).toBe('?page=3')
    await go(router, 1)
    await expectPage(81)
    expect(router.state.location.search).toBe('?page=81')
  })

  it('returns to the page a book was resumed on, which its link did not name', async () => {
    saveBookPrefs('b1', { page: 40 })
    const router = open()
    await expectPage(40)
    await jump('Chapter 5')
    await expectPage(81)
    await go(router, -1)
    await expectPage(40)
    await go(router, -1)
    expect(await screen.findByText('Library')).toBeInTheDocument()
  })

  it('returns to the page last turned to before the jump', async () => {
    const router = open('?page=3')
    await expectPage(3)
    await act(
      async () => void window.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowRight' }))
    )
    await expectPage(4)
    await jump('Chapter 5')
    await expectPage(81)
    await go(router, -1)
    await expectPage(4)
  })

  it('adds no entry for a jump to the page on screen', async () => {
    const router = open('?page=81')
    await expectPage(81)
    await jump('Chapter 5')
    // The next page turned is not taken for a jump either.
    await act(
      async () => void window.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowRight' }))
    )
    await expectPage(82)
    await go(router, -1)
    expect(await screen.findByText('Library')).toBeInTheDocument()
  })

  it('keeps the view mode when going back, and says so in the address', async () => {
    const router = open('?page=4&view=spread')
    await expectPage(4)
    await jump('Chapter 6')
    await expectPage(90)
    await userEvent.click(screen.getByRole('button', { name: 'More actions' }))
    await userEvent.click(screen.getByRole('menuitemradio', { name: /^page/i }))
    await waitFor(() => expect(router.state.location.search).toBe('?page=90'))
    await go(router, -1)
    await expectPage(4)
    expect(router.state.location.search).toBe('?page=4')
  })

  it('shows each page of the browser’s own PDF viewer in a new frame', async () => {
    // jsdom keeps no history for frames; reusing one is what adds a step to it.
    const router = open('?page=3&view=pdf')
    const frame = await screen.findByTitle('Test Book')
    expect(frame).toHaveAttribute('src', '/media/books/b1/file#page=3')
    await userEvent.click(screen.getByRole('button', { name: 'More actions' }))
    await userEvent.click(screen.getByRole('menuitemradio', { name: /^page/i }))
    await jump('Chapter 5')
    await userEvent.click(screen.getByRole('button', { name: 'More actions' }))
    await userEvent.click(screen.getByRole('menuitemradio', { name: /pdf/i }))
    const jumped = await screen.findByTitle('Test Book')
    await go(router, -1)
    await waitFor(() =>
      expect(screen.getByTitle('Test Book')).toHaveAttribute('src', '/media/books/b1/file#page=3')
    )
    expect(screen.getByTitle('Test Book')).not.toBe(jumped)
  })

  it.each([
    ['without a return path', null],
    ['with one', { from: '/library' }],
  ])('leaves in one click of its own back button after jumps, %s', async (_, state) => {
    const router = open('', { state })
    await expectPage(1)
    await jump('Chapter 5')
    await jump('Chapter 6')
    await expectPage(90)
    await userEvent.click(screen.getByRole('button', { name: 'Back' }))
    expect(await screen.findByText('Library')).toBeInTheDocument()
    expect(router.state.location.pathname).toBe('/library')
  })

  it('counts a jump when a page is turned before the address has caught up', async () => {
    const router = open('?page=3')
    await expectPage(3)
    await userEvent.click(await screen.findByRole('button', { name: 'Contents' }))
    const chapter = await screen.findByRole('button', { name: 'Chapter 5' })
    await act(async () => {
      flushSync(() => chapter.click())
      window.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowRight' }))
    })
    await expectPage(82)
    expect(router.state.location.state).toEqual({ readerJumps: 1 })

    // Going back leaves that count behind with its entry.
    await go(router, -1)
    await expectPage(3)
    await act(
      async () => void window.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowRight' }))
    )
    await expectPage(4)
    expect(router.state.location.state?.readerJumps ?? 0).toBe(0)
  })

  it('keeps the return path with the pages jumped to, for a reload', async () => {
    const router = open('', { state: { from: '/library' } })
    await expectPage(1)
    await jump('Chapter 5')
    await waitFor(() =>
      expect(router.state.location.state).toEqual({ from: '/library', readerJumps: 1 })
    )
  })

  it('follows a step back made while the book is loading', async () => {
    const router = open('?page=3')
    await expectPage(3)
    await jump('Chapter 5')
    await expectPage(81)
    cleanup()
    // The same history, as after a reload, with the book yet to arrive.
    const answer = vi.mocked(api.get).getMockImplementation()!
    let arrive = () => {}
    const waiting = new Promise<void>((resolve) => (arrive = resolve))
    vi.mocked(api.get).mockImplementation((url) =>
      url === '/books/b1' ? waiting.then(() => answer(url)) : answer(url)
    )
    render(<RouterProvider router={router} />)
    await go(router, -1)
    await act(async () => arrive())
    await expectPage(3)
    expect(router.state.location.search).toBe('?page=3')
  })

  it('returns to the exact page of a text book for someone who reads in spreads', async () => {
    const router = open('?page=3&view=spread', { book: { ...PDF, mime_type: 'text/markdown' } })
    expect(await screen.findByText('3 / 100')).toBeInTheDocument()
    await jump('Chapter 5')
    expect(await screen.findByText('81 / 100')).toBeInTheDocument()
    await go(router, -1)
    expect(await screen.findByText('3 / 100')).toBeInTheDocument()
  })

  it('goes back in a Markdown book too', async () => {
    const router = open('', { book: { ...PDF, mime_type: 'text/markdown', filename: 'test.md' } })
    expect(await screen.findByText('1 / 100')).toBeInTheDocument()
    await jump('Chapter 5')
    expect(await screen.findByText('81 / 100')).toBeInTheDocument()
    await go(router, -1)
    expect(await screen.findByText('1 / 100')).toBeInTheDocument()
    expect(await screen.findByText('Text of /books/b1/page/1/text')).toBeInTheDocument()
  })
})
