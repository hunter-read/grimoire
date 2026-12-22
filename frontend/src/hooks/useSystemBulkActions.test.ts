import { describe, it, expect, vi, beforeEach } from 'vitest'
import { renderHook, act } from '@testing-library/react'
import useSystemBulkActions from './useSystemBulkActions'
import type { Shelf } from './useShelf'

vi.mock('../api', () => ({
  default: { get: vi.fn(), post: vi.fn() },
  bulk: { addTags: vi.fn(), update: vi.fn() },
}))

type Books = Shelf['loadedBooks']

// A shelf edit is either patched in place or, when it moves a book, reloaded;
// the filter menu's options are refetched only when a tag changed.
function setup(books: Books) {
  const shelf = {
    loadedBooks: books,
    updateBooks: vi.fn(),
    reload: vi.fn(),
    refreshFacets: vi.fn(),
  }
  const { result } = renderHook(() => useSystemBulkActions(shelf))
  return { shelf, result }
}

const book = { id: 'b1', title: 'PHB', category: 'core', tags: ['old'] } as unknown as Books[number]

beforeEach(() => vi.clearAllMocks())

describe('useSystemBulkActions - applyBookEdits', () => {
  it('refreshes the filter options when an edit changes tags', () => {
    const { shelf, result } = setup([book])
    act(() => result.current.applyBookEdits({ b1: { tags: ['old', 'NPC'] } }))
    expect(shelf.updateBooks).toHaveBeenCalled()
    expect(shelf.refreshFacets).toHaveBeenCalledTimes(1)
  })

  it('leaves them alone when no tag changed', () => {
    const { shelf, result } = setup([book])
    act(() => result.current.applyBookEdits({ b1: { description: 'New' } as never }))
    expect(shelf.updateBooks).toHaveBeenCalled()
    expect(shelf.refreshFacets).not.toHaveBeenCalled()
  })

  it('leaves them alone for a whole-book save whose tags are the same', () => {
    // The single editor and a cover upload send the whole book, tags included.
    const { shelf, result } = setup([{ ...book, tags: ['old', 'NPC'] }])
    act(() =>
      result.current.applyBookEdits({
        b1: { ...book, description: 'New', tags: ['npc', 'old'] } as never,
      })
    )
    expect(shelf.refreshFacets).not.toHaveBeenCalled()
  })

  it('refreshes them for a book the shelf has not loaded', () => {
    // Edited from the search results: the shelf cannot tell what changed.
    const { shelf, result } = setup([])
    act(() => result.current.applyBookEdits({ b9: { tags: ['NPC'] } }))
    expect(shelf.refreshFacets).toHaveBeenCalledTimes(1)
  })

  it('reloads everything, facets included, when an edit moves a book', () => {
    const { shelf, result } = setup([book])
    act(() => result.current.applyBookEdits({ b1: { category: 'adventures', tags: ['new'] } }))
    expect(shelf.reload).toHaveBeenCalledTimes(1)
    // The reload fetches the facets itself; no second request for them.
    expect(shelf.refreshFacets).not.toHaveBeenCalled()
  })
})
